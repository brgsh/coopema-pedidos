from datetime import date, timedelta
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from assembleias.models import Encontro
from cooperados.models import Cooperado, Propriedade, UnidadeProdutiva, VinculoUnidade
from fornecimentos import servicos as fornecimentos
from fornecimentos.models import Lancamento, PrecoProduto, Programa, TabelaPreco
from pedidos.models import Produto

from . import sobras
from .models import Apuracao, Categoria, Conta, Movimento


class Base(TestCase):
    def setUp(self):
        self.hoje = timezone.localdate()
        self.ano = self.hoje.year - 1
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.conta = Conta.objects.create(nome='Banco', saldo_inicial=D('0'), data_saldo=date(self.ano - 1, 1, 1))
        self.ana = Cooperado.objects.create(nome='Ana')
        self.beto = Cooperado.objects.create(nome='Beto')
        self.client.force_login(self.admin)

    def lancar(self, tipo, categoria, valor, mes=5):
        cat = Categoria.objects.get(**({'chave': categoria} if categoria.islower() and ' ' not in categoria else {'nome': categoria}))
        return Movimento.objects.create(tipo=tipo, descricao=cat.nome, categoria=cat, valor=D(valor),
                                        data=date(self.ano, mes, 10), criado_por=self.admin)

    def movimentos(self, comercio, trator=None):
        trator = trator or {}
        total = {}
        for fonte in (comercio, trator):
            for c, v in fonte.items():
                total[c] = total.get(c, 0) + D(v)
        return mock.patch.object(sobras, 'movimentos_dos_associados', return_value={
            'comercializacao': {c.pk: D(v) for c, v in comercio.items()},
            'trator': {c.pk: D(v) for c, v in trator.items()},
            'outras': {c.pk: v for c, v in total.items()}})

    def assembleia(self, ano=None, **extra):
        dados = dict(tipo=Encontro.AGO, data=date((ano or self.ano) + 1, 3, 20), status=Encontro.REALIZADA,
                     criado_por=self.admin)
        dados.update(extra)
        return Encontro.objects.create(**dados)


class ApuracaoTests(Base):
    def test_resultado_por_operacao_com_administrativas_rateadas(self):
        self.lancar('receita', 'taxa_vendas', 1000)
        self.lancar('despesa', 'Embalagens e caixas', 200)      # direta da comercialização
        self.lancar('receita', 'trator', 500)
        self.lancar('despesa', 'combustivel', 100)              # direta do trator
        self.lancar('despesa', 'Contador e assessoria jurídica', 120)  # administrativa
        linhas, indiretas = sobras.resultado_por_operacao(self.ano)
        por = {l['operacao']: l for l in linhas}
        self.assertEqual(indiretas, D('120'))
        self.assertEqual((por['comercializacao']['margem'], por['trator']['margem']), (800, 400))
        # rateio pela margem: 800/1200 e 400/1200
        self.assertEqual((por['comercializacao']['rateio'], por['trator']['rateio']), (D('80.00'), D('40.00')))
        self.assertEqual(por['comercializacao']['resultado'] + por['trator']['resultado'], D('1080'))

    def test_patrimonial_e_fates_ficam_fora(self):
        self.lancar('receita', 'taxa_vendas', 1000)
        self.lancar('despesa', 'fates', 300)
        self.lancar('receita', 'capital_social', 5000)
        linhas, indiretas = sobras.resultado_por_operacao(self.ano)
        self.assertEqual(sum(l['resultado'] for l in linhas), D('1000'))

    def test_sobras_10_5_e_restante_pelo_movimento(self):
        self.lancar('receita', 'taxa_vendas', 1000)
        with self.movimentos({self.ana: 300, self.beto: 100}):
            a = sobras.apurar(self.ano)
        self.assertEqual((a.sobras, a.reserva, a.fates, a.restante), (D('1000'), D('100.00'), D('50.00'), D('850.00')))
        partes = {r.cooperado: r.sobra for r in a.rateios.all()}
        self.assertEqual(partes, {self.ana: D('637.50'), self.beto: D('212.50')})
        self.assertEqual(sum(partes.values()), a.restante)

    def test_percentuais_abaixo_do_minimo_sao_recusados(self):
        with self.assertRaisesMessage(ValidationError, 'mínimo 10%'):
            sobras.apurar(self.ano, perc_reserva=D('9'))
        with self.assertRaisesMessage(ValidationError, 'mínimo 10%'):
            sobras.apurar(self.ano, perc_fates=D('4'))

    def test_perda_e_coberta_pela_reserva_e_o_resto_rateado(self):
        # exercício anterior aprova 1000 de reserva
        Apuracao.objects.create(ano=self.ano - 1, status=Apuracao.APROVADA, reserva=D('100'), a_reserva=D('0'))
        self.lancar('despesa', 'Embalagens e caixas', 300)  # só despesa: perda de 300
        with self.movimentos({self.ana: 100, self.beto: 100}):
            a = sobras.apurar(self.ano)
        self.assertEqual((a.perdas, a.perda_coberta, a.perda_rateada), (D('300'), D('100'), D('200')))
        self.assertEqual({r.cooperado: r.perda for r in a.rateios.all()}, {self.ana: D('100.00'), self.beto: D('100.00')})

    def test_sem_movimento_nao_ha_rateio_mas_a_apuracao_existe(self):
        self.lancar('receita', 'taxa_vendas', 100)
        with self.movimentos({}):
            a = sobras.apurar(self.ano)
        self.assertEqual((a.sobras, a.rateios.count()), (D('100'), 0))

    def test_movimento_real_de_vendas(self):
        produto = Produto.objects.create(nome='Alface', unidade='maço')
        tabela = TabelaPreco.objects.create(nome='Geral', inicio=date(self.ano, 1, 1), fim=date(self.ano, 12, 31),
                                            taxa=D('10'))
        PrecoProduto.objects.create(tabela=tabela, produto=produto, preco=D('10'))
        unidade = UnidadeProdutiva.objects.create(nome='Fam Ana', caf_numero='C1')
        VinculoUnidade.objects.create(cooperado=self.ana, unidade=unidade)
        Propriedade.objects.create(unidade=unidade, nome='Sítio')
        f, _ = fornecimentos.atribuir(cooperado=self.ana, produto=produto, programa=Programa.objects.get(sigla='PNAE Estadual'),
                                      data_entrega=date(self.ano, 5, 10), quantidade=D('100'), usuario=self.admin)
        fornecimentos.responder(f, 'confirmar')
        fornecimentos.registrar_entrega(f, f.quantidade_confirmada)
        fornecimentos.conferir(f, f.quantidade_entregue)
        self.assertEqual(sobras.movimentos_dos_associados(self.ano)['comercializacao'], {self.ana.pk: D('1000.00')})
        self.assertEqual(sobras.movimentos_dos_associados(self.ano + 1)['comercializacao'], {})


class AprovacaoTests(Base):
    def apurada(self):
        self.lancar('receita', 'taxa_vendas', 1000)
        with self.movimentos({self.ana: 300, self.beto: 100}):
            return sobras.apurar(self.ano)

    def test_assembleia_decide_o_destino_e_lanca_nos_extratos(self):
        a = self.apurada()
        sobras.aprovar(a, self.admin, self.assembleia(), a_distribuir=D('400'), a_reserva=D('50'), retido=D('400'))
        a.refresh_from_db()
        self.assertEqual(a.status, Apuracao.APROVADA)
        credito = {l.cooperado: l.valor for l in Lancamento.objects.filter(tipo=Lancamento.AJUSTE)}
        self.assertEqual(credito, {self.ana: D('300.00'), self.beto: D('100.00')})  # 400 em 3:1... 637,5×(400/850)
        self.assertEqual(sobras.saldo_da_reserva(), D('150.00'))   # 100 (10%) + 50 reforço
        self.assertEqual(sobras.saldo_do_fates(), D('50.00'))
        with self.assertRaisesMessage(ValidationError, 'já foi aprovado'):
            sobras.apurar(self.ano)

    def test_decisao_precisa_fechar_com_o_restante(self):
        a = self.apurada()
        with self.assertRaisesMessage(ValidationError, 'fechar com o restante'):
            sobras.aprovar(a, self.admin, self.assembleia(), a_distribuir=D('10'), a_reserva=D('0'), retido=D('0'))

    def test_assembleia_tem_que_ser_a_ordinaria_das_contas_do_exercicio(self):
        a = self.apurada()
        for enc, msg in ((self.assembleia(tipo=Encontro.AGE), 'ordinária'),
                         (self.assembleia(ano=self.ano + 1), 'examinou as contas de'),
                         (self.assembleia(status=Encontro.RASCUNHO), 'ordinária')):
            with self.assertRaisesMessage(ValidationError, msg):
                sobras.aprovar(a, self.admin, enc, a_distribuir=D('0'), a_reserva=D('0'), retido=a.restante)

    def test_fates_gasto_diminui_o_saldo(self):
        a = self.apurada()
        sobras.aprovar(a, self.admin, self.assembleia(), a_distribuir=D('0'), a_reserva=D('0'), retido=a.restante)
        Movimento.objects.create(tipo='despesa', descricao='Curso', categoria=Categoria.objects.get(chave='fates'),
                                 valor=D('20'), data=self.hoje, criado_por=self.admin)
        self.assertEqual(sobras.saldo_do_fates(), D('30.00'))

    def test_perdas_rateadas_viram_desconto(self):
        self.lancar('despesa', 'Embalagens e caixas', 200)
        with self.movimentos({self.ana: 100, self.beto: 100}):
            a = sobras.apurar(self.ano)
        sobras.aprovar(a, self.admin, self.assembleia(), a_distribuir=D('0'), a_reserva=D('0'), retido=D('0'))
        self.assertEqual({l.cooperado: l.valor for l in Lancamento.objects.filter(tipo=Lancamento.DESCONTO)},
                         {self.ana: D('100.00'), self.beto: D('100.00')})


class TelaTests(Base):
    def test_tela_apurar_e_aprovar(self):
        self.lancar('receita', 'taxa_vendas', 1000)
        url = reverse('sobras')
        self.assertContains(self.client.get(url, {'ano': self.ano}), 'Resultado de')
        with self.movimentos({self.ana: 100}):
            self.client.post(reverse('sobras_acao', args=[self.ano, 'apurar']), {'perc_reserva': '10', 'perc_fates': '5'})
        self.assertContains(self.client.get(url, {'ano': self.ano}), 'à disposição da assembleia')
        enc = self.assembleia()
        self.client.post(reverse('sobras_acao', args=[self.ano, 'aprovar']), {
            'encontro': enc.pk, 'a_distribuir': '850', 'a_reserva': '0', 'retido': '0'})
        self.assertEqual(Apuracao.objects.get().status, 'aprovada')
        self.assertEqual(self.client.get(reverse('sobras_acao', args=[self.ano, 'apurar'])).status_code, 404)

    def test_fiscal_consulta_mas_nao_apura(self):
        from pedidos.models import MembroEquipe
        fiscal = User.objects.create_user('fiscal', password='x', is_staff=True)
        MembroEquipe.objects.create(user=fiscal, perfil='conselho_fiscal')
        self.client.force_login(fiscal)
        self.assertEqual(self.client.get(reverse('sobras')).status_code, 200)
        self.assertEqual(self.client.post(reverse('sobras_acao', args=[self.ano, 'apurar']), {}).status_code, 403)


class AtaTests(Base):
    def test_ata_da_ago_traz_o_resultado_do_exercicio(self):
        from assembleias import servicos as assembleias
        enc = self.assembleia()
        self.assertIn('Demonstrativo das sobras ou perdas do exercício de %d' % self.ano, assembleias.gerar_ata(enc))
        self.lancar('receita', 'taxa_vendas', 1000)
        with self.movimentos({self.ana: 100}):
            sobras.apurar(self.ano)
        ata = assembleias.gerar_ata(enc)
        self.assertIn('Resultado apurado do exercício de %d' % self.ano, ata)
        self.assertIn('Fundo de Reserva R$ 100,00 (10%)', ata)
        self.assertNotIn('[[', ata)
