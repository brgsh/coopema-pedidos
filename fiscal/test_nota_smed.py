from datetime import timedelta
from decimal import Decimal as D

from django.core import mail
from django.core.exceptions import ValidationError
from django.test import override_settings

from recibos.models import DocumentosSemana, ModeloRecibo, Recibo
from recibos.tests import MIDIA, SEMANA, Base

from . import envio, servicos
from .models import PRODUCAO, SAIDA, Nota, RegraFiscal


@override_settings(MEDIA_ROOT=MIDIA, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class NotaDaSmedTests(Base):
    def setUp(self):
        super().setUp()
        DocumentosSemana.objects.all().delete()
        DocumentosSemana.objects.create(rede=self.rede, data=SEMANA, modalidade=self.m['emef'], empenhos='27028/2026')
        modelo = ModeloRecibo.objects.filter(rede=self.rede).first()
        self.recibos = []
        for n, (escola, itens) in enumerate([(self.alfa, {self.alface: '10', self.beterraba: '2'}),
                                             (self.gama, {self.beterraba: '1.5'})], 7001):
            e = self.entrega(escola, self.m['emef'], itens)
            self.recibos.append(Recibo.objects.create(rede=self.rede, numero=n, entrega=e, data=SEMANA, escola=escola,
                                                      modalidade=self.m['emef'], modelo=modelo, dados={}, hash='x' * 64,
                                                      emitido_por=self.admin))
        self.regra = RegraFiscal.objects.filter(tipo=SAIDA, finalidade=1).first()
        Nota.objects.filter(status__in=servicos.ATIVAS).exclude(status=Nota.AUTORIZADA).delete()

    def test_soma_por_produto_e_nao_repete_recibo(self):
        fim = SEMANA + timedelta(days=6)
        recibos = servicos.recibos_sem_nota(self.rede, self.m['emef'], SEMANA, fim)
        self.assertEqual([r.numero for r in recibos], [7001, 7002])
        nota = servicos.nota_da_smed(self.rede, self.m['emef'], self.regra, self.admin, recibos)
        itens = {i.produto.nome: (i.quantidade, i.valor_unitario) for i in nota.itens.all()}
        self.assertEqual(itens, {'ALFACE': (D('10'), D('3.66')), 'BETERRABA': (D('3.5'), D('4.33'))})
        self.assertEqual((nota.recibos, nota.empenho_numero, nota.entrega_em), ('7001 7002', '27028/2026', SEMANA))
        self.assertEqual(servicos.recibos_sem_nota(self.rede, self.m['emef'], SEMANA, fim), [], 'já estão na nota')
        nota.delete()
        Nota.objects.filter(status=Nota.RASCUNHO).delete()
        with self.assertRaisesMessage(ValidationError, 'ao menos um recibo'):
            servicos.nota_da_smed(self.rede, self.m['emef'], self.regra, self.admin, [])

    def test_tela(self):
        self.client.force_login(self.admin)
        url = f'/nota-da-smed/?rede={self.rede.pk}&modalidade={self.m["emef"].pk}&de={SEMANA}&ate={SEMANA}'
        r = self.client.get(url)
        self.assertContains(r, '7001')
        self.assertContains(r, 'BETERRABA')
        r = self.client.post('/nota-da-smed/', {'rede': self.rede.pk, 'modalidade': self.m['emef'].pk, 'de': SEMANA,
                                                'ate': SEMANA, 'recibo': [self.recibos[0].pk], 'regra': self.regra.pk})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Nota.objects.order_by('-pk').first().recibos, '7001')

    def test_email_com_xml_e_danfe(self):
        nota = Nota.objects.filter(status=Nota.AUTORIZADA).exclude(xml_autorizado='').first()
        if nota is None:
            self.skipTest('base de testes sem nota autorizada com XML')
        with self.assertRaisesMessage(ValidationError, 'E-mail inválido'):
            envio.enviar(nota, self.admin, 'nao-e-email')
        r = envio.enviar(nota, self.admin, 'escola@exemplo.org, outra@exemplo.org')
        self.assertEqual(r.erro, '')
        [m] = mail.outbox
        self.assertEqual(m.to, ['escola@exemplo.org', 'outra@exemplo.org'])
        self.assertEqual(sorted(a[2] for a in m.attachments), ['application/pdf', 'application/xml'])
        self.assertEqual(nota.envios.count(), 1)

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend', EMAIL_HOST='')
    def test_sem_servidor_de_email_explica(self):
        nota = Nota.objects.filter(status=Nota.AUTORIZADA).exclude(xml_autorizado='').first()
        if nota is None:
            self.skipTest('base de testes sem nota autorizada com XML')
        with self.assertRaisesMessage(ValidationError, 'EMAIL_HOST'):
            envio.enviar(nota, self.admin, 'escola@exemplo.org')
