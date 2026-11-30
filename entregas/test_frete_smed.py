import io
import zipfile
from datetime import date, timedelta
from decimal import Decimal as D

from django.core.exceptions import ValidationError
from django.test import override_settings

from recibos.models import ModeloRecibo, Recibo
from recibos.tests import MIDIA, SEMANA, Base

from . import frete_smed as fs
from .models import AjusteFrete, PesoProduto, PrecoFrete, Transportadora


@override_settings(MEDIA_ROOT=MIDIA)
class FreteSmedTests(Base):
    def setUp(self):
        super().setUp()
        modelo = ModeloRecibo.objects.filter(rede=self.rede).first()
        self.t = Transportadora.objects.create(nome='Transportes Gravataí', rede=self.rede, email='t@exemplo.org')
        n = 9000
        for escola, rota, itens in ((self.alfa, self.r1, {self.alface: '20', self.beterraba: '3'}),
                                    (self.gama, self.r2, {self.beterraba: '5'})):
            e = self.entrega(escola, self.m['emef'], itens, rota=rota)
            n += 1
            Recibo.objects.create(rede=self.rede, numero=n, entrega=e, data=SEMANA, escola=escola,
                                  modalidade=self.m['emef'], modelo=modelo, dados={'rota': rota.numero}, hash='x' * 64,
                                  emitido_por=self.admin)
        self.entrega(self.beta, self.m['emei'], {self.beterraba: '50'}, rota=self.r1)  # sem recibo: não conta

    def test_romaneio_kg_pelo_termo_e_pacote(self):
        rotas, sem_peso = fs.romaneio(self.rede, SEMANA)
        self.assertEqual(sem_peso, ['ALFACE (UN)'])
        PesoProduto.objects.create(rede=self.rede, produto=self.alface, unidade='UN', kg_por_unidade=D('0.25'))
        rotas, sem_peso = fs.romaneio(self.rede, SEMANA)
        self.assertEqual(sem_peso, [])
        self.assertEqual([(r['rota'], r['kg']) for r in rotas], [(1, D('8.000')), (2, D('5.000'))])
        self.assertEqual(rotas[0]['produtos']['ALFACE'], (D('20'), 'UN', D('5.00')))
        conteudo, _, _ = fs.pacote(self.rede, SEMANA, self.t)
        nomes = zipfile.ZipFile(io.BytesIO(conteudo)).namelist()
        self.assertTrue(any(n.startswith('rota 1/romaneio') for n in nomes), nomes)
        self.assertTrue(any(n.startswith('rota 2/') for n in nomes))
        self.assertTrue(any('AVISO' in n for n in nomes), 'recibo de teste sem hash válido não é impresso')

    def test_apuracao_com_ajuste_fecha_no_financeiro_e_cancela(self):
        PesoProduto.objects.create(rede=self.rede, produto=self.alface, unidade='UN', kg_por_unidade=D('0.25'))
        inicio, fim = SEMANA - timedelta(days=SEMANA.weekday()), SEMANA + timedelta(days=6)
        a = fs.apurar(self.t, inicio, fim)
        self.assertFalse(a['pode_fechar'], 'sem preço')
        PrecoFrete.objects.create(transportadora=self.t, preco_kg=D('0.80'), inicio=date(2026, 1, 1))
        AjusteFrete.objects.create(transportadora=self.t, data=SEMANA, rota=2, kg=D('-1'), motivo='Escola fechada, voltou 1 kg',
                                   registrado_por=self.admin)
        AjusteFrete.objects.create(transportadora=self.t, data=SEMANA, valor=D('10'), motivo='Viagem extra combinada',
                                   registrado_por=self.admin)
        a = fs.apurar(self.t, inicio, fim)
        self.assertEqual((a['kg'], a['valor_kg'], a['valor']), (D('12.000'), D('9.60'), D('19.60')))
        ap = fs.fechar(self.t, inicio, fim, self.admin)
        m = fs.movimento(ap)
        self.assertEqual((m.valor, m.categoria.chave, m.contraparte), (D('19.60'), 'fretes', 'Transportes Gravataí'))
        self.assertEqual(AjusteFrete.objects.filter(apuracao=ap).count(), 2)
        with self.assertRaisesMessage(ValidationError, 'Já há apuração'):
            fs.fechar(self.t, inicio, fim, self.admin)
        fs.cancelar(ap, self.admin, 'kg errado na rota 2')
        m.refresh_from_db()
        self.assertTrue(m.cancelado)
        self.assertEqual(AjusteFrete.objects.filter(apuracao__isnull=True).count(), 2, 'ajustes voltam a ficar abertos')

    def test_telas(self):
        self.client.force_login(self.adm)
        self.assertContains(self.client.get(f'/frete-smed/?data={SEMANA}'), 'Rota 1')
        self.assertEqual(self.client.get(f'/frete-smed/?data={SEMANA}&formato=zip')['Content-Type'], 'application/zip')
        self.assertEqual(self.client.get(f'/frete-smed/?data={SEMANA}&formato=pdf')['Content-Type'], 'application/pdf')
        self.assertEqual(self.client.get('/frete-smed/apuracao/').status_code, 200)
        self.assertEqual(self.client.get('/frete-smed/cadastros/').status_code, 200)
