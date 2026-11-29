"""Contingência SVC-AN: XML com tpEmis 6, endereço e raiz próprios, travas para não duplicar número."""
from unittest import mock

from django.core.exceptions import ValidationError
from lxml import etree

from . import consultas, nfe, sefaz
from .models import Configuracao, Nota
from .test_sefaz import NS, Falsa, envelope, protocolo, ret_envio
from .tests import Base


class ContingenciaTests(Base):
    def ligar(self):
        return sefaz.entrar_em_contingencia('SEFAZ-RS sem resposta desde as 9h', self.admin)

    def test_justificativa_obrigatoria_e_historico(self):
        with self.assertRaisesMessage(ValidationError, '15 a 256'):
            sefaz.entrar_em_contingencia('fora', self.admin)
        cfg = self.ligar()
        self.assertTrue(cfg.contingencia_inicio)
        self.assertEqual(cfg.history.first().history_change_reason[:15], 'contingência SV')
        with self.assertRaisesMessage(ValidationError, 'já está ligada'):
            self.ligar()

    def test_xml_em_contingencia_passa_no_esquema(self):
        self.ligar()
        n = self.preparar(self.nota())
        self.assertEqual((n.tipo_emissao, n.chave[34]), (6, '6'))
        raiz = etree.fromstring(n.xml.encode())
        self.assertEqual(nfe.validar(raiz), [])
        q = lambda t: raiz.findtext(f'.//{{{NS}}}ide/{{{NS}}}{t}')
        self.assertEqual(q('tpEmis'), '6')
        self.assertEqual(q('xJust'), 'SEFAZ-RS sem resposta desde as 9h')
        self.assertTrue(q('dhCont'))

    def test_transmite_na_svc_an_assincrono_e_aceita_a_origem(self):
        self.ligar()
        n = self.preparar(self.nota())
        conexao = sefaz.Conexao(2, self.certificado, autorizador=sefaz.SVC_AN)
        self.assertEqual(conexao.sessao.verify, str(sefaz.RAIZ_SVC_AN))
        bruto = etree.tostring(ret_envio(n.chave))
        with mock.patch.object(conexao.sessao, 'post', return_value=mock.Mock(status_code=200, content=bruto)) as post:
            sefaz.transmitir(n, self.admin, conexao)
        url, corpo = post.call_args[0][0], post.call_args[1]['data'].decode()
        self.assertEqual(url, 'https://hom.sefazvirtual.fazenda.gov.br/NFeAutorizacao4/NFeAutorizacao4.asmx')
        self.assertIn('<indSinc>0</indSinc>', corpo)
        n.refresh_from_db()
        self.assertEqual(n.status, Nota.AUTORIZADA, n.motivo)
        self.assertIn(url, sefaz.origens_oficiais(2, 'autorizacao'))

    def test_nota_assinada_no_modo_errado_nao_transmite(self):
        n = self.preparar(self.nota())  # normal
        self.ligar()
        with self.assertRaisesMessage(ValidationError, 'Assinar de novo em contingência'):
            sefaz.transmitir(n, self.admin, Falsa())
        n = sefaz.reabrir_para_assinar(n, self.admin)
        numero = n.numero
        self.preparar(n)
        self.assertEqual((n.numero, n.tipo_emissao, n.status), (numero, 6, Nota.PRONTA), 'mesmo número, nova chave')
        sefaz.sair_da_contingencia(self.admin)
        with self.assertRaisesMessage(ValidationError, 'contingência foi encerrada'):
            sefaz.transmitir(n, self.admin, Falsa())

    def test_nao_reabre_nota_ja_transmitida_nem_sai_com_pendente(self):
        self.ligar()
        n = self.preparar(self.nota())
        with self.assertRaises(ValidationError):  # sem resposta: fica pendente
            sefaz.transmitir(n, self.admin, Falsa(ConnectionError('tempo esgotado')))
        n.refresh_from_db()
        with self.assertRaisesMessage(ValidationError, 'nunca foi transmitida'):
            sefaz.reabrir_para_assinar(n)
        with self.assertRaisesMessage(ValidationError, 'sem resposta'):
            sefaz.sair_da_contingencia(self.admin)

    def test_eventos_nao_vao_para_a_svc_an(self):
        c = sefaz.Conexao(2, self.certificado, autorizador=sefaz.SVC_AN)
        with self.assertRaisesMessage(ValidationError, 'não existe na contingência'):
            c.chamar('evento', '<x/>')
