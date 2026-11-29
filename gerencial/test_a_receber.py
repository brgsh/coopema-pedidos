from datetime import date, datetime, timedelta, timezone as tz
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import override_settings

from fiscal.models import PRODUCAO, SAIDA, Nota, Participante, RegraFiscal
from financeiro import servicos as financeiro
from financeiro.models import Categoria, Movimento
from pedidos.models import Cliente, ItemPedido, Pedido
from recibos.models import DocumentosSemana, ModeloRecibo, Recibo
from recibos.tests import MIDIA, SEMANA, Base

from . import a_receber

HOJE = SEMANA + timedelta(days=40)


@override_settings(MEDIA_ROOT=MIDIA)
class AReceberTests(Base):
    def setUp(self):
        super().setUp()
        DocumentosSemana.objects.all().delete()
        self.modelo = ModeloRecibo.objects.filter(rede=self.rede).first()

    def recibo(self, entrega, numero):
        return Recibo.objects.create(rede=self.rede, numero=numero, entrega=entrega, data=entrega.data,
                                     escola=entrega.escola, modalidade=entrega.modalidade, modelo=self.modelo,
                                     dados={}, hash='x' * 64, emitido_por=self.admin)

    def test_smed_com_recibo_sem_nota(self):
        e1 = self.entrega(self.alfa, self.m['emef'], {self.alface: '10', self.beterraba: '2'})
        e2 = self.entrega(self.gama, self.m['emef'], {self.beterraba: '1'})
        self.recibo(e1, 1)
        self.recibo(e2, 2)
        e3 = self.entrega(self.beta, self.m['emei'], {self.alface: '5'})  # sem recibo: não conta
        s = a_receber.situacao(HOJE)
        [linha] = s['nao_faturado']
        self.assertEqual((linha['origem'], linha['valor']), ('SMED', D('36.60') + D('8.66') + D('4.33')))
        self.assertEqual(linha['dias'], 40)
        self.recibo(e3, 3)
        DocumentosSemana.objects.create(rede=self.rede, data=SEMANA, modalidade=self.m['emef'], notas='123')
        [linha] = a_receber.situacao(HOJE)['nao_faturado']
        self.assertEqual(linha['valor'], D('18.30'), 'EMEF já tem NF; sobra a EMEI')

    def test_estado_e_nota_em_aberto_por_faixa(self):
        u = User.objects.create(username='colegio')
        cliente = Cliente.objects.create(user=u, nome='Colégio Morungava')
        p = Pedido.objects.create(cliente=cliente, data_entrega=SEMANA)
        ItemPedido.objects.create(pedido=p, produto=self.alface, quantidade=D('10'), preco=D('2.50'))
        s = a_receber.situacao(HOJE)
        [l] = s['nao_faturado']
        self.assertEqual((l['origem'], l['valor'], l['avisos']), ('Estado', D('25.00'), ['sem AF anexada']))

        part = Participante.objects.create(nome='Colégio Morungava', documento='92941681000100', logradouro='R',
                                           bairro='C', codigo_municipio='4309209', municipio='Gravataí', cep='94000000')
        regra = RegraFiscal.objects.get(tipo=SAIDA)
        nota = Nota.objects.create(tipo=SAIDA, regra=regra, participante=part, ambiente=PRODUCAO, serie=1, numero=77,
                                   status=Nota.AUTORIZADA, pedido=p, valor_total=D('25.00'),
                                   emissao=datetime(2026, 10, 27, 15, tzinfo=tz.utc))
        categoria = Categoria.objects.filter(tipo='receita').first()
        m = Movimento(tipo=Movimento.RECEITA, categoria=categoria, descricao='NF-e 77', valor=D('25.00'),
                      data=date(2026, 10, 27), vencimento=date(2026, 10, 27), origem='nfe', origem_id=nota.pk,
                      criado_por=self.admin)
        financeiro.lancar(m, self.admin)
        Nota.objects.filter(pk=nota.pk).update(movimento=m)
        s = a_receber.situacao(HOJE)
        self.assertEqual(s['nao_faturado'], [], 'pedido com nota sai de "não faturado"')
        [l] = [x for x in s['em_aberto'] if x['numero'] == 77]  # a base de testes da SMED tem outra NF
        self.assertEqual((l['numero'], l['dias'], l['faixa']), (77, 39, 'ate60'))
        [c] = [x for x in s['compradores'] if x['comprador'] == 'Colégio Morungava']
        self.assertEqual((c['faturado'], c['ate60'], c['total']), (D('25.00'), D('25.00'), D('25.00')))
        Movimento.objects.filter(pk=m.pk).update(data_pagamento=HOJE)
        self.assertFalse([x for x in a_receber.situacao(HOJE)['em_aberto'] if x['numero'] == 77], 'recebida sai')

    def test_tela_e_pendencia(self):
        self.client.force_login(self.direcao)
        r = self.client.get('/gestao/a-receber/')
        self.assertContains(r, 'Entregue e não faturado')
        self.client.force_login(self.operador)
        self.assertEqual(self.client.get('/gestao/a-receber/').status_code, 403)
