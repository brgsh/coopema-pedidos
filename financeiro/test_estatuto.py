"""Autorização da assembleia (art. 36 e 31, VI), taxa em ata (art. 7º, a), livros (art. 47) e restituição parcelada (art. 13, § 2º)."""

from datetime import date, timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from assembleias.models import Encontro, Livro
from cooperados import capital
from cooperados.models import Cooperado, ParcelaCapital
from fornecimentos.models import TabelaPreco
from gerencial import servicos as gerencial

from . import servicos
from .models import Categoria, Conta, Movimento


class Base(TestCase):
    def setUp(self):
        self.hoje = timezone.localdate()
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.conta = Conta.objects.create(nome='Banco', saldo_inicial=D('0'), data_saldo=self.hoje - timedelta(days=900))
        self.client.force_login(self.admin)

    def assembleia(self, **extra):
        dados = dict(tipo=Encontro.AGO, data=self.hoje - timedelta(days=10), status=Encontro.REALIZADA, criado_por=self.admin)
        dados.update(extra)
        return Encontro.objects.create(**dados)

    def movimento(self, chave, tipo='despesa', **extra):
        return Movimento(tipo=tipo, descricao='x', categoria=Categoria.objects.get(chave=chave), valor=D('1000'),
                         data=self.hoje, **extra)


class AutorizacaoTests(Base):
    def test_categorias_do_art_36_exigem_assembleia(self):
        m = self.movimento('auditoria')
        with self.assertRaisesMessage(ValidationError, 'exige autorização da assembleia'):
            servicos.lancar(m, self.admin)
        m.autorizacao = self.assembleia()
        servicos.lancar(m, self.admin)
        self.assertEqual(Movimento.objects.count(), 1)

    def test_assembleia_precisa_estar_realizada_e_ser_anterior(self):
        with self.assertRaisesMessage(ValidationError, 'já realizada'):
            servicos.lancar(self.movimento('compra_imoveis', autorizacao=self.assembleia(status=Encontro.RASCUNHO)), self.admin)
        with self.assertRaisesMessage(ValidationError, 'posterior'):
            servicos.lancar(self.movimento('compra_imoveis', autorizacao=self.assembleia(data=self.hoje + timedelta(days=5))),
                            self.admin)
        reuniao = self.assembleia(tipo=Encontro.ADMINISTRACAO)
        with self.assertRaisesMessage(ValidationError, 'assembleia geral'):
            servicos.lancar(self.movimento('financiamentos', 'receita', autorizacao=reuniao), self.admin)

    def test_alienar_ou_onerar_imovel_exige_extraordinaria(self):
        ago = self.assembleia()
        with self.assertRaisesMessage(ValidationError, 'extraordinária'):
            servicos.lancar(self.movimento('venda_imoveis', 'receita', autorizacao=ago), self.admin)
        age = self.assembleia(tipo=Encontro.AGE)
        servicos.lancar(self.movimento('venda_imoveis', 'receita', autorizacao=age), self.admin)

    def test_categoria_comum_nao_exige_e_parcelas_herdam(self):
        servicos.lancar(self.movimento('combustivel'), self.admin)
        m = self.movimento('auditoria', autorizacao=self.assembleia())
        criados = servicos.lancar(m, self.admin, parcelas=3)
        self.assertTrue(all(c.autorizacao_id for c in criados))

    def test_financiamento_e_imovel_ficam_fora_do_resultado(self):
        age = self.assembleia(tipo=Encontro.AGE)
        servicos.lancar(self.movimento('financiamentos', 'receita', autorizacao=age), self.admin)
        r = servicos.resultado(self.hoje - timedelta(days=1), self.hoje + timedelta(days=1))
        self.assertEqual(r['total_receitas'], 0)

    def test_tela_de_lancamento_mostra_o_campo(self):
        self.assertContains(self.client.get(reverse('lancamento_novo')), 'Assembleia que autorizou')


class TaxaEmAtaTests(Base):
    def test_visao_geral_avisa_tabela_sem_assembleia(self):
        t = TabelaPreco.objects.create(nome='Geral', inicio=self.hoje - timedelta(days=5), fim=self.hoje + timedelta(days=5),
                                       taxa=D('10'))
        textos = [i['texto'] for g in gerencial.pendencias(self.admin) for i in g['itens']]
        self.assertTrue(any('não tem a assembleia que a aprovou' in x for x in textos), textos)
        t.aprovada_em = self.assembleia()
        t.save()
        textos = [i['texto'] for g in gerencial.pendencias(self.admin) for i in g['itens']]
        self.assertFalse(any('não tem a assembleia' in x for x in textos))


class LivrosTests(Base):
    def test_regularidade_dos_livros(self):
        mat = Livro.objects.create(tipo=Livro.MATRICULA)
        fiscal = Livro.objects.create(tipo=Livro.FISCAIS)
        self.assertFalse(mat.regular())
        self.assertFalse(fiscal.regular())
        mat.aberto_em, fiscal.autenticado_em = self.hoje, self.hoje
        self.assertTrue(mat.regular() and fiscal.regular())

    def test_encerramento_exige_abertura(self):
        livro = Livro(tipo=Livro.ATAS_AG, encerrado_em=self.hoje)
        with self.assertRaisesMessage(ValidationError, 'sem termo de abertura'):
            livro.full_clean()

    def test_tela_e_alertas(self):
        self.assertContains(self.client.get(reverse('assembleias_livros')), 'Sem livro em uso')
        r = self.client.post(reverse('assembleias_livro_novo'), {'tipo': 'matricula', 'numero': 1, 'formato': 'encadernado'})
        self.assertRedirects(r, reverse('assembleias_livros'))
        textos = [i['texto'] for g in gerencial.pendencias(self.admin) for i in g['itens']]
        self.assertTrue(any('sem termo de abertura' in x for x in textos), textos)


class RestituicaoParceladaTests(Base):
    def setUp(self):
        super().setUp()
        self.ano = self.hoje.year
        self.socio = Cooperado.objects.create(nome='Ana', matricula='1')
        capital.subscrever(self.socio, self.admin, data=self.hoje - timedelta(days=60))
        for p in self.socio.parcelas_capital.all():
            capital.receber_parcela(p, self.admin, data=self.hoje, conta=self.conta)
        self.socio.situacao, self.socio.desligamento = Cooperado.DESLIGADO, date(self.ano - 1, 6, 10)
        self.socio.save()
        self.ago = self.assembleia(data=date(self.ano, 1, 1))

    def test_parcelas_iguais_a_partir_do_exercicio_seguinte(self):
        with self.assertRaisesMessage(ValidationError, 'exercício seguinte'):
            capital.programar_restituicao(self.socio, self.admin, encontro=self.ago, parcelas=3,
                                          primeiro_vencimento=date(self.ano - 1, 12, 1))
        capital.programar_restituicao(self.socio, self.admin, encontro=self.ago, parcelas=3,
                                      primeiro_vencimento=date(self.ano, 1, 15))
        parcelas = list(self.socio.parcelas_capital.filter(devolucao=True))
        self.assertEqual([p.valor for p in parcelas], [D('50.00')] * 3)
        self.assertEqual(sum(p.valor for p in parcelas), capital.integralizado(self.socio))
        with self.assertRaisesMessage(ValidationError, 'em andamento'):
            capital.programar_restituicao(self.socio, self.admin, encontro=self.ago, parcelas=2,
                                          primeiro_vencimento=date(self.ano, 2, 1))

    def test_pagar_parcela_baixa_o_capital_e_sai_do_caixa(self):
        capital.programar_restituicao(self.socio, self.admin, encontro=self.ago, parcelas=3,
                                      primeiro_vencimento=date(self.ano, 1, 15))
        primeira = self.socio.parcelas_capital.filter(devolucao=True).first()
        capital.pagar_restituicao(primeira, self.admin, data=self.hoje, conta=self.conta)
        self.assertEqual(capital.integralizado(self.socio), D('100.00'))
        with self.assertRaisesMessage(ValidationError, 'já foi paga'):
            capital.pagar_restituicao(primeira, self.admin, data=self.hoje, conta=self.conta)
        with self.assertRaisesMessage(ValidationError, 'Pagar restituição'):
            capital.receber_parcela(self.socio.parcelas_capital.filter(devolucao=True).last(), self.admin,
                                    data=self.hoje, conta=self.conta)

    def test_restituicao_parcelada_nao_conta_como_atraso_do_associado(self):
        capital.programar_restituicao(self.socio, self.admin, encontro=self.ago, parcelas=2,
                                      primeiro_vencimento=date(self.ano, 1, 15))
        linha = [l for l in capital.linhas() if l['cooperado'] == self.socio][0]
        self.assertEqual(linha['atrasadas'], 0)
        textos = [i['texto'] for g in gerencial.pendencias(self.admin) for i in g['itens']]
        self.assertTrue(any('parcelas de restituição de capital vencidas' in x for x in textos), textos)

    def test_pela_tela(self):
        self.client.post(reverse('capital_programar', args=[self.socio.pk]), {
            'encontro': self.ago.pk, 'parcelas': '2', 'vencimento': date(self.ano, 1, 20).isoformat()})
        p = ParcelaCapital.objects.filter(devolucao=True).first()
        self.assertContains(self.client.get(reverse('capital_socio', args=[self.socio.pk])), 'Restituição de capital: 1/2')
        self.client.post(reverse('capital_pagar_restituicao', args=[p.pk]), {'data': self.hoje.isoformat(), 'conta': self.conta.pk})
        p.refresh_from_db()
        self.assertEqual(p.pago_em, self.hoje)
