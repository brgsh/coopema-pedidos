"""Transmissão à SEFAZ com respostas simuladas no formato oficial (Manual de Orientação do Contribuinte)."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from lxml import etree

from . import nfe, sefaz
from .models import CartaCorrecao, Configuracao, Inutilizacao, Nota
from .tests import Base

NS, SOAP = nfe.NS, sefaz.SOAP


def envelope(conteudo):
    return etree.fromstring(f'<soap:Envelope xmlns:soap="{SOAP}"><soap:Body><nfeResultMsg>{conteudo}'
                            f'</nfeResultMsg></soap:Body></soap:Envelope>'.encode())


def protocolo(chave, codigo='100', motivo='Autorizado o uso da NF-e', numero='143260000000001'):
    agora = timezone.localtime().isoformat(timespec='seconds')
    return (f'<protNFe xmlns="{NS}" versao="4.00"><infProt><tpAmb>2</tpAmb><verAplic>RS20261030</verAplic>'
            f'<chNFe>{chave}</chNFe><dhRecbto>{agora}</dhRecbto><nProt>{numero}</nProt>'
            f'<digVal>AAAAAAAAAAAAAAAAAAAAAAAAAAA=</digVal><cStat>{codigo}</cStat><xMotivo>{motivo}</xMotivo>'
            f'</infProt></protNFe>')


def ret_envio(chave=None, lote='104', **prot):
    corpo = protocolo(chave, **prot) if chave else ''
    return envelope(f'<retEnviNFe xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><verAplic>RS</verAplic><cStat>{lote}</cStat>'
                    f'<xMotivo>Lote processado</xMotivo><cUF>43</cUF><dhRecbto>2026-10-30T10:00:00-03:00</dhRecbto>'
                    f'{"<infRec><nRec>431234567890123</nRec><tMed>1</tMed></infRec>" if lote == "103" else ""}{corpo}</retEnviNFe>')


def ret_evento(chave, codigo='135', tipo='110111', sequencia=1, lote='128'):
    agora = timezone.localtime().isoformat(timespec='seconds')
    return envelope(f'<retEnvEvento xmlns="{NS}" versao="1.00"><idLote>1</idLote><tpAmb>2</tpAmb><verAplic>RS</verAplic>'
                    f'<cOrgao>43</cOrgao><cStat>{lote}</cStat><xMotivo>Lote de evento processado</xMotivo>'
                    f'<retEvento versao="1.00"><infEvento><tpAmb>2</tpAmb><verAplic>RS</verAplic><cOrgao>43</cOrgao>'
                    f'<cStat>{codigo}</cStat><xMotivo>Evento registrado e vinculado a NF-e</xMotivo><chNFe>{chave}</chNFe>'
                    f'<tpEvento>{tipo}</tpEvento><xEvento>Evento</xEvento><nSeqEvento>{sequencia}</nSeqEvento>'
                    f'<dhRegEvento>{agora}</dhRegEvento><nProt>143260000000099</nProt></infEvento></retEvento></retEnvEvento>')


class Falsa(sefaz.Conexao):
    """Conexão que não sai do computador: devolve as respostas da fila e guarda o que seria enviado."""

    def __init__(self, *respostas):
        self.ambiente, self.respostas, self.enviados = 2, list(respostas), []

    def chamar(self, servico, conteudo):
        self.enviados.append((servico, conteudo))
        resposta = self.respostas.pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta


class TransmissaoTests(Base):
    def pronta(self):
        return self.preparar(self.nota())

    def test_status_do_servico(self):
        c = Falsa(envelope(f'<retConsStatServ xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><verAplic>RS</verAplic>'
                           '<cStat>107</cStat><xMotivo>Servico em Operacao</xMotivo><cUF>43</cUF>'
                           '<dhRecbto>2026-10-30T10:00:00-03:00</dhRecbto></retConsStatServ>'))
        self.assertEqual(sefaz.status_servico(2, c), ('107', 'Servico em Operacao'))

    def test_autorizada_guarda_protocolo_e_nfeproc_valido(self):
        n = self.pronta()
        c = Falsa(ret_envio(n.chave))
        sefaz.transmitir(n, self.admin, c)
        self.assertEqual((n.status, n.protocolo), (Nota.AUTORIZADA, '143260000000001'))
        self.assertIn(n.xml, c.enviados[0][1])  # a NF-e foi exatamente como assinada
        self.assertIn(n.xml, n.xml_autorizado)
        self.assertEqual(nfe.validar(etree.fromstring(n.xml_autorizado.encode()), nfe.ESQUEMAS / 'procNFe_v4.00.xsd'), [])
        self.assertTrue(sefaz.danfe(n).startswith(b'%PDF'))

    def test_rejeitada_pode_ser_corrigida_e_reassinada_com_o_mesmo_numero(self):
        n = self.pronta()
        sefaz.transmitir(n, self.admin, Falsa(ret_envio(n.chave, codigo='539', motivo='Duplicidade de NF-e com diferenca na Chave')))
        self.assertEqual(n.status, Nota.REJEITADA)
        self.assertIn('539', n.motivo)
        numero = n.numero
        self.preparar(n)
        self.assertEqual((n.status, n.numero), (Nota.PRONTA, numero))

    def test_denegada_e_lote_recusado(self):
        n = self.pronta()
        sefaz.transmitir(n, self.admin, Falsa(ret_envio(n.chave, codigo='302', motivo='Uso Denegado')))
        self.assertEqual(n.status, Nota.DENEGADA)
        outra = self.pronta()
        sefaz.transmitir(outra, self.admin, Falsa(ret_envio(lote='215')))
        self.assertEqual(outra.status, Nota.REJEITADA)

    def test_sem_resposta_nao_reassina_e_a_consulta_recupera_a_autorizacao(self):
        n = self.pronta()
        chave = n.chave
        with self.assertRaisesMessage(ValidationError, 'Consultar na SEFAZ'):
            sefaz.transmitir(n, self.admin, Falsa(ConnectionError('tempo esgotado')))
        n.refresh_from_db()
        self.assertEqual((n.status, n.chave), (Nota.PRONTA, chave))
        self.assertFalse(n.editavel())
        consulta = envelope(f'<retConsSitNFe xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><verAplic>RS</verAplic>'
                            f'<cStat>100</cStat><xMotivo>Autorizado o uso da NF-e</xMotivo><cUF>43</cUF>'
                            f'<dhRecbto>2026-10-30T10:00:00-03:00</dhRecbto><chNFe>{chave}</chNFe>{protocolo(chave)}</retConsSitNFe>')
        sefaz.consultar(n, Falsa(consulta))
        self.assertEqual(n.status, Nota.AUTORIZADA)
        self.assertTrue(n.xml_autorizado)

    def test_duplicidade_consulta_e_recupera(self):
        n = self.pronta()
        consulta = envelope(f'<retConsSitNFe xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><verAplic>RS</verAplic>'
                            f'<cStat>100</cStat><xMotivo>Autorizado</xMotivo><cUF>43</cUF><dhRecbto>2026-10-30T10:00:00-03:00</dhRecbto>'
                            f'<chNFe>{n.chave}</chNFe>{protocolo(n.chave)}</retConsSitNFe>')
        sefaz.transmitir(n, self.admin, Falsa(ret_envio(n.chave, codigo='204', motivo='Duplicidade de NF-e'), consulta))
        self.assertEqual(n.status, Nota.AUTORIZADA)

    def test_consulta_de_nota_que_nao_consta(self):
        n = self.pronta()
        sefaz.consultar(n, Falsa(envelope(f'<retConsSitNFe xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><verAplic>RS</verAplic>'
                                          '<cStat>217</cStat><xMotivo>NF-e nao consta na base de dados da SEFAZ</xMotivo>'
                                          '<cUF>43</cUF><dhRecbto>2026-10-30T10:00:00-03:00</dhRecbto>'
                                          f'<chNFe>{n.chave}</chNFe></retConsSitNFe>')))
        self.assertEqual(n.status, Nota.PRONTA)
        self.assertIn('pode transmitir', n.motivo)

    def test_lote_em_processamento_guarda_recibo(self):
        n = self.pronta()
        sefaz.transmitir(n, self.admin, Falsa(ret_envio(lote='103')))
        self.assertEqual((n.status, n.recibo), (Nota.PRONTA, '431234567890123'))

    def test_protocolo_de_outra_chave_e_recusado(self):
        n = self.pronta()
        with self.assertRaisesMessage(ValidationError, 'outra chave'):
            sefaz.transmitir(n, self.admin, Falsa(ret_envio('4' * 44)))


class EventosTests(Base):
    def autorizada(self):
        n = self.preparar(self.nota())
        sefaz.transmitir(n, self.admin, Falsa(ret_envio(n.chave)))
        return n

    def test_cancelamento_valido_no_esquema_e_registrado(self):
        n = self.autorizada()
        c = Falsa(ret_evento(n.chave))
        sefaz.cancelar(n, 'Pedido cancelado pelo comprador', self.admin, certificado=self.certificado, conexao=c)
        self.assertEqual((n.status, n.cancelamento_protocolo), (Nota.CANCELADA, '143260000000099'))
        enviado = etree.fromstring(f'<x>{c.enviados[0][1]}</x>'.encode())[0]
        self.assertEqual(nfe.validar(enviado, nfe.ESQUEMAS / 'cancelamento' / 'envEventoCancNFe_v1.00.xsd'), [])
        self.assertEqual(nfe.validar(etree.fromstring(n.xml_cancelamento.encode()),
                                     nfe.ESQUEMAS / 'cancelamento' / 'procEventoCancNFe_v1.00.xsd'), [])
        self.assertTrue(sefaz.danfe(n).startswith(b'%PDF'))

    def test_cancelamento_exige_prazo_e_justificativa(self):
        n = self.autorizada()
        with self.assertRaisesMessage(ValidationError, '15 a 255'):
            sefaz.cancelar(n, 'curta', self.admin, certificado=self.certificado, conexao=Falsa())
        n.autorizada_em = timezone.now() - timedelta(hours=25)
        with self.assertRaisesMessage(ValidationError, '24 horas'):
            sefaz.cancelar(n, 'Pedido cancelado pelo comprador', self.admin, certificado=self.certificado, conexao=Falsa())

    def test_evento_nao_registrado(self):
        n = self.autorizada()
        with self.assertRaisesMessage(ValidationError, '501'):
            sefaz.cancelar(n, 'Pedido cancelado pelo comprador', self.admin, certificado=self.certificado,
                           conexao=Falsa(ret_evento(n.chave, codigo='501')))
        self.assertEqual(n.status, Nota.AUTORIZADA)

    def test_carta_de_correcao_numerada_e_valida(self):
        n = self.autorizada()
        c = Falsa(ret_evento(n.chave, tipo='110110'), ret_evento(n.chave, tipo='110110', sequencia=2))
        sefaz.carta_correcao(n, 'Corrigir o complemento do endereco de entrega: bloco B', self.admin,
                             certificado=self.certificado, conexao=c)
        segunda = sefaz.carta_correcao(n, 'Corrigir o numero do empenho para 2026NE000123', self.admin,
                                       certificado=self.certificado, conexao=c)
        self.assertEqual(segunda.sequencia, 2)
        self.assertEqual(CartaCorrecao.objects.filter(nota=n).count(), 2)
        enviado = etree.fromstring(f'<x>{c.enviados[0][1]}</x>'.encode())[0]
        self.assertEqual(nfe.validar(enviado, nfe.ESQUEMAS / 'cce' / 'envCCe_v1.00.xsd'), [])
        self.assertIn(nfe.CONDICAO_DE_USO_CCE, c.enviados[0][1])

    def test_inutilizacao(self):
        rejeitada = self.preparar(self.nota())  # número 1
        sefaz.transmitir(rejeitada, self.admin, Falsa(ret_envio(rejeitada.chave, codigo='225', motivo='Falha no Schema')))
        autorizada = self.autorizada()  # número 2
        with self.assertRaisesMessage(ValidationError, 'não pode ser inutilizada'):
            sefaz.inutilizar(serie=1, inicio=1, fim=2, justificativa='Numeros nao utilizados por falha', usuario=self.admin,
                             certificado=self.certificado, conexao=Falsa())
        agora = timezone.localtime().isoformat(timespec='seconds')
        resposta = envelope(f'<retInutNFe xmlns="{NS}" versao="4.00"><infInut><tpAmb>2</tpAmb><verAplic>RS</verAplic>'
                            f'<cStat>102</cStat><xMotivo>Inutilizacao de numero homologado</xMotivo><cUF>43</cUF>'
                            f'<ano>26</ano><CNPJ>18028147000155</CNPJ><mod>55</mod><serie>1</serie><nNFIni>1</nNFIni>'
                            f'<nNFFin>1</nNFFin><dhRecbto>{agora}</dhRecbto><nProt>143260000000077</nProt></infInut></retInutNFe>')
        c = Falsa(resposta)
        registro = sefaz.inutilizar(serie=1, inicio=1, fim=1, justificativa='Nota rejeitada e nao corrigida',
                                    usuario=self.admin, certificado=self.certificado, conexao=c)
        self.assertEqual(registro.protocolo, '143260000000077')
        enviado = etree.fromstring(c.enviados[0][1].encode())
        self.assertEqual(nfe.validar(enviado, nfe.ESQUEMAS / 'inutNFe_v4.00.xsd'), [])
        rejeitada.refresh_from_db()
        self.assertEqual(rejeitada.status, Nota.INUTILIZADA)
        self.assertEqual(Configuracao.atual().proximo_numero, 3)
        self.assertEqual(Inutilizacao.objects.count(), 1)


class ConexaoTests(Base):
    def test_envelope_soap_e_cabecalho_da_sefaz_rs(self):
        from unittest import mock
        conexao = sefaz.Conexao(2, self.certificado)
        resposta = mock.Mock(status_code=200, content=etree.tostring(envelope(
            f'<retConsStatServ xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><verAplic>RS</verAplic><cStat>107</cStat>'
            '<xMotivo>Servico em Operacao</xMotivo><cUF>43</cUF><dhRecbto>2026-10-30T10:00:00-03:00</dhRecbto></retConsStatServ>')))
        with mock.patch.object(conexao.sessao, 'post', return_value=resposta) as post:
            self.assertEqual(sefaz.status_servico(2, conexao)[0], '107')
        url, kwargs = post.call_args[0][0], post.call_args[1]
        self.assertEqual(url, 'https://nfe-homologacao.sefazrs.rs.gov.br/ws/NfeStatusServico/NfeStatusServico4.asmx')
        self.assertEqual(kwargs['headers']['SOAPAction'],
                         '"http://www.portalfiscal.inf.br/nfe/wsdl/NFeStatusServico4/nfeStatusServicoNF"')
        corpo = kwargs['data'].decode()
        self.assertIn('<nfeDadosMsg xmlns="http://www.portalfiscal.inf.br/nfe/wsdl/NFeStatusServico4">', corpo)
        self.assertIn('<tpAmb>2</tpAmb><cUF>43</cUF><xServ>STATUS</xServ>', corpo)
        self.assertEqual(conexao.sessao.verify, str(sefaz.RAIZ_ICP))

    def test_403_e_falha_soap_viram_mensagem(self):
        from unittest import mock
        conexao = sefaz.Conexao(2, self.certificado)
        with mock.patch.object(conexao.sessao, 'post', return_value=mock.Mock(status_code=403, content=b'')):
            with self.assertRaisesMessage(ValidationError, 'recusou o certificado'):
                sefaz.status_servico(2, conexao)
        falha = f'<soap:Envelope xmlns:soap="{SOAP}"><soap:Body><soap:Fault><faultstring>Servidor ocupado</faultstring></soap:Fault></soap:Body></soap:Envelope>'
        with mock.patch.object(conexao.sessao, 'post', return_value=mock.Mock(status_code=500, content=falha.encode())):
            with self.assertRaisesMessage(ValidationError, 'Servidor ocupado'):
                sefaz.status_servico(2, conexao)


class TelasTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def test_fluxo_pela_tela_com_sefaz_simulada(self):
        from unittest import mock
        n = self.preparar(self.nota())
        url = reverse('fiscal_nota', args=[n.pk])
        self.assertContains(self.client.get(url), 'Transmitir à SEFAZ-RS')
        with mock.patch.object(sefaz, 'conectar', return_value=Falsa(ret_envio(n.chave))):
            r = self.client.post(url, {'acao': 'transmitir'}, follow=True)
        self.assertContains(r, 'Autorizado o uso')
        self.assertContains(r, 'Cancelar na SEFAZ')
        self.assertContains(r, 'Registrar carta de correção')
        pdf = self.client.get(reverse('fiscal_danfe', args=[n.pk]))
        self.assertEqual(pdf['Content-Type'], 'application/pdf')
        with mock.patch.object(sefaz, 'conectar', return_value=Falsa(ret_evento(n.chave, tipo='110110'))), \
                mock.patch.object(nfe, 'carregar_certificado', return_value=self.certificado):
            r = self.client.post(url, {'acao': 'carta', 'texto': 'Corrigir o complemento do endereco: bloco B'}, follow=True)
        self.assertContains(r, 'Carta de correção 1 registrada')
        self.assertEqual(self.client.get(reverse('fiscal_xml_cce', args=[n.pk, 1])).status_code, 200)
        with mock.patch.object(sefaz, 'conectar', return_value=Falsa(ret_evento(n.chave))), \
                mock.patch.object(nfe, 'carregar_certificado', return_value=self.certificado):
            self.client.post(url, {'acao': 'cancelar', 'justificativa': 'Pedido cancelado pelo comprador'})
        n.refresh_from_db()
        self.assertEqual(n.status, Nota.CANCELADA)
        self.assertEqual(self.client.get(reverse('fiscal_xml_de', args=[n.pk, 'cancelamento'])).status_code, 200)
        self.assertEqual(self.client.get(reverse('fiscal_inutilizacoes')).status_code, 200)

    def test_testar_conexao(self):
        from unittest import mock
        c = Falsa(envelope(f'<retConsStatServ xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><verAplic>RS</verAplic>'
                           '<cStat>107</cStat><xMotivo>Servico em Operacao</xMotivo><cUF>43</cUF>'
                           '<dhRecbto>2026-10-30T10:00:00-03:00</dhRecbto></retConsStatServ>'))
        with mock.patch.object(sefaz, 'conectar', return_value=c):
            r = self.client.post(reverse('fiscal_testar_conexao'), follow=True)
        self.assertContains(r, 'SEFAZ-RS respondeu: 107')
        r = self.client.post(reverse('fiscal_testar_conexao'), follow=True)
        self.assertContains(r, 'não configurado')
