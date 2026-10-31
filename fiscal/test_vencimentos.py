"""Vencimento, emissão e alerta de cancelamento da NF-e no financeiro (branch feat/financeiro-vencimentos-parcelas)."""

import io
from datetime import date, datetime, timedelta, timezone as fuso_utc
from decimal import Decimal as D
from zoneinfo import ZoneInfo

from django.core.management import call_command
from django.urls import reverse
from lxml import etree

from financeiro import servicos as financeiro
from financeiro.models import Apuracao, Categoria, Conta, Movimento
from pedidos.models import MembroEquipe

from . import lancamento, nfe
from .models import Nota
from .tests import Base

BRASILIA = ZoneInfo('America/Sao_Paulo')
NS = nfe.NS


class VencimentoDaNotaTests(Base):
    def setUp(self):
        super().setUp()
        self.vendas = Categoria.objects.get(chave='vendas')
        self.venda.categoria_financeira = self.vendas
        self.venda.pagamento, self.venda.a_prazo, self.venda.prazo_pagamento = '04', True, 30
        self.venda.save()

    def autorizada(self, emissao, regra=None):
        """Nota pronta com a emissão escolhida (um datetime com fuso), já autorizada como no fluxo da SEFAZ."""
        n = self.nota(regra=regra or self.venda)
        self.preparar(n)
        Nota.objects.filter(pk=n.pk).update(emissao=emissao, status=Nota.AUTORIZADA)
        n.refresh_from_db()
        return n

    def lancado(self, emissao, regra=None):
        n = self.autorizada(emissao, regra)
        self.assertEqual(lancamento.lancar(n), '')
        n.refresh_from_db()
        return n, n.movimento

    def test_a_prazo_soma_o_prazo_da_regra_e_mantem_a_competencia(self):
        n, m = self.lancado(datetime(2026, 5, 4, 12, 0, tzinfo=BRASILIA))
        self.assertEqual((m.data, m.emissao, m.vencimento), (date(2026, 5, 4), date(2026, 5, 4), date(2026, 6, 3)))
        self.assertEqual((m.origem, m.origem_id, m.valor), ('nfe', n.pk, n.valor_total))

    def test_virada_de_20_de_dezembro_para_janeiro(self):
        n, m = self.lancado(datetime(2026, 12, 20, 12, 0, tzinfo=BRASILIA))
        self.assertEqual((m.data, m.vencimento), (date(2026, 12, 20), date(2027, 1, 19)))
        dez = financeiro.resultado(date(2026, 12, 1), date(2026, 12, 31))
        jan = financeiro.resultado(date(2027, 1, 1), date(2027, 1, 31))
        self.assertEqual((dez['total_receitas'], jan['total_receitas']), (n.valor_total, D('0')))
        self.assertEqual(financeiro.totais_em_aberto(date(2027, 1, 5))['receber']['n_vencidos'], 0)
        self.assertEqual(financeiro.totais_em_aberto(date(2027, 1, 20))['receber']['n_vencidos'], 1)

    def test_a_vista_e_forma_90_e_entrada_vencem_na_emissao(self):
        quando = datetime(2026, 5, 4, 12, 0, tzinfo=BRASILIA)
        self.venda.a_prazo = False
        self.venda.save()
        self.assertEqual(self.lancado(quando)[1].vencimento, date(2026, 5, 4))
        self.venda.a_prazo, self.venda.pagamento = True, '90'
        self.venda.save()
        self.assertEqual(self.lancado(quando)[1].vencimento, date(2026, 5, 4), 'forma 90 = sem pagamento: sem fatura')
        self.entrada.categoria_financeira = Categoria.objects.get(chave='devolucoes_vendas')
        self.entrada.save()
        m = self.lancado(quando, regra=self.entrada)[1]
        self.assertEqual((m.tipo, m.vencimento), ('despesa', date(2026, 5, 4)), 'nota de entrada: vence na emissão')

    def test_competencia_usa_o_dia_local_como_o_xml(self):
        """22h30 de 31/12 em Brasília já é 01/01 em UTC: a competência e o exercício são os de Brasília."""
        quando = datetime(2027, 1, 1, 1, 30, tzinfo=fuso_utc.utc)
        self.assertEqual(quando.astimezone(BRASILIA).date(), date(2026, 12, 31))
        n, m = self.lancado(quando)
        self.assertEqual((m.data, m.emissao), (date(2026, 12, 31), date(2026, 12, 31)))
        self.assertEqual(m.vencimento, date(2027, 1, 30))

    def test_exercicio_aprovado_impede_o_lancamento_sem_derrubar_a_nota(self):
        Apuracao.objects.create(ano=2026, status=Apuracao.APROVADA)
        n = self.autorizada(datetime(2026, 5, 4, 12, 0, tzinfo=BRASILIA))
        motivo = lancamento.lancar(n)
        self.assertIn('já foi aprovado', motivo)
        n.refresh_from_db()
        self.assertEqual((n.status, n.movimento), (Nota.AUTORIZADA, None))
        self.assertFalse(Movimento.objects.filter(origem='nfe').exists())

    def test_xml_e_financeiro_dizem_o_mesmo_vencimento_e_valor(self):
        n = self.nota(regra=self.venda)
        self.preparar(n)
        n.refresh_from_db()
        raiz = etree.fromstring(n.xml.encode())
        q = lambda caminho: raiz.findtext('.//' + '/'.join(f'{{{NS}}}{parte}' for parte in caminho.split('/')))
        n.status = Nota.AUTORIZADA
        n.save()
        self.assertEqual(lancamento.lancar(n), '')
        n.refresh_from_db()
        m = n.movimento
        self.assertEqual(q('dup/dVenc'), m.vencimento.isoformat())
        self.assertEqual(D(q('dup/vDup')), m.valor)
        self.assertEqual(D(q('ICMSTot/vNF')), m.valor)
        self.assertEqual(D(q('fat/vLiq')), m.valor)
        self.assertEqual(m.emissao, nfe.dia_da_emissao(n))

    def test_sem_fatura_no_xml_quando_a_regra_nao_e_a_prazo(self):
        self.venda.a_prazo = False
        self.venda.save()
        n = self.nota(regra=self.venda)
        self.preparar(n)
        self.assertNotIn('<dup>', n.xml)
        self.assertIsNone(nfe.vencimento_da_fatura(n))

    def test_cancelar_nota_cancela_lancamento_em_aberto(self):
        n, m = self.lancado(datetime(2026, 5, 4, 12, 0, tzinfo=BRASILIA))
        Nota.objects.filter(pk=n.pk).update(status=Nota.CANCELADA)
        n.refresh_from_db()
        lancamento.cancelar(n, self.admin)
        m.refresh_from_db()
        self.assertTrue(m.cancelado)
        self.assertEqual(list(financeiro.notas_canceladas_com_lancamento_ativo()), [])


class AlertaDeNotaCanceladaTests(Base):
    def setUp(self):
        super().setUp()
        self.venda.categoria_financeira = Categoria.objects.get(chave='vendas')
        self.venda.save()
        self.banco = Conta.objects.create(nome='Sicredi', saldo_inicial=D('0'), data_saldo=date(2020, 1, 1))
        n = self.nota(regra=self.venda)
        self.preparar(n)
        Nota.objects.filter(pk=n.pk).update(status=Nota.AUTORIZADA)
        n.refresh_from_db()
        lancamento.lancar(n)
        n.refresh_from_db()
        self.n, self.m = n, n.movimento
        direcao = self.direcao = self.criar('direcao', 'direcao')
        self.client.force_login(direcao)

    def criar(self, nome, perfil):
        from django.contrib.auth.models import User
        user = User.objects.create_user(nome, password='x', is_staff=True)
        MembroEquipe.objects.create(user=user, perfil=perfil)
        return user

    def cancelar_nota(self):
        Nota.objects.filter(pk=self.n.pk).update(status=Nota.CANCELADA)
        self.n.refresh_from_db()
        lancamento.cancelar(self.n, self.admin)

    def test_alerta_persiste_enquanto_o_recebimento_esta_baixado_e_ativo(self):
        financeiro.baixar(self.m, self.admin, data=date.today(), conta=self.banco)
        self.cancelar_nota()
        self.m.refresh_from_db()
        self.assertTrue(self.m.pago() and not self.m.cancelado, 'nada é desfeito sozinho')
        self.assertEqual(list(financeiro.notas_canceladas_com_lancamento_ativo()), [self.n])
        pagina = self.client.get(reverse('financeiro'))
        self.assertEqual(list(pagina.context['para_resolver']), [self.n])
        self.assertContains(pagina, 'Para resolver')
        self.assertContains(pagina, f'{self.n.numero:09d}' if self.n.numero else 'NF-e')

    def test_estornar_sozinho_nao_resolve(self):
        financeiro.baixar(self.m, self.admin, data=date.today(), conta=self.banco)
        self.cancelar_nota()
        financeiro.estornar(self.m, self.admin, 'recebimento lançado errado')
        self.assertEqual(list(financeiro.notas_canceladas_com_lancamento_ativo()), [self.n])
        self.assertContains(self.client.get(reverse('financeiro')), 'Para resolver')

    def test_resolve_estornando_e_cancelando_o_lancamento(self):
        financeiro.baixar(self.m, self.admin, data=date.today(), conta=self.banco)
        self.cancelar_nota()
        financeiro.estornar(self.m, self.direcao, 'recebimento lançado errado')
        financeiro.cancelar(self.m, self.direcao, 'nota cancelada na SEFAZ')
        self.assertEqual(list(financeiro.notas_canceladas_com_lancamento_ativo()), [])
        self.assertNotContains(self.client.get(reverse('financeiro')), 'Para resolver')

    def test_sem_alerta_para_nota_vigente_ou_lancamento_em_aberto_cancelado_junto(self):
        self.assertEqual(list(financeiro.notas_canceladas_com_lancamento_ativo()), [])
        self.cancelar_nota()     # lançamento estava em aberto: o fiscal cancela junto
        self.assertEqual(list(financeiro.notas_canceladas_com_lancamento_ativo()), [])

    def test_alerta_so_aparece_para_quem_ve_o_financeiro(self):
        financeiro.baixar(self.m, self.admin, data=date.today(), conta=self.banco)
        self.cancelar_nota()
        self.client.force_login(self.criar('adm', 'administrativo'))
        self.assertEqual(self.client.get(reverse('financeiro')).status_code, 403)


class ConferenciaMonetariaTests(Base):
    """A auditoria compara o lançamento com o XML (vNF e vDup) sem alterar nada."""

    def rodar(self):
        saida = io.StringIO()
        call_command('auditar_financeiro', stdout=saida)
        return saida.getvalue()

    def lancada(self):
        self.venda.categoria_financeira = Categoria.objects.get(chave='vendas')
        self.venda.pagamento, self.venda.a_prazo, self.venda.prazo_pagamento = '04', True, 30
        self.venda.save()
        n = self.nota(regra=self.venda)
        self.preparar(n)
        Nota.objects.filter(pk=n.pk).update(status=Nota.AUTORIZADA, xml_autorizado=n.xml)
        n.refresh_from_db()
        lancamento.lancar(n)
        n.refresh_from_db()
        return n

    def test_fluxo_atual_nao_tem_divergencia(self):
        self.lancada()
        self.assertNotIn('A12', self.rodar())

    def test_a12_aponta_valor_do_lancamento_diferente_do_xml(self):
        n = self.lancada()
        Movimento.objects.filter(pk=n.movimento_id).update(valor=n.movimento.valor + D('1.00'))
        texto = self.rodar()
        self.assertIn('A12', texto)
        self.assertIn('vNF', texto)

    def test_a12_aponta_vencimento_diferente_da_duplicata(self):
        n = self.lancada()
        Movimento.objects.filter(pk=n.movimento_id).update(vencimento=n.movimento.vencimento + timedelta(days=3))
        self.assertIn('dVenc', self.rodar())
