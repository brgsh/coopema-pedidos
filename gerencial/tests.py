from datetime import time, timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from atendimento import servicos as atendimento
from cooperados.models import Cooperado, DocumentoCooperado, Propriedade, UnidadeProdutiva, VinculoUnidade
from fornecimentos import servicos as fornecimentos
from fornecimentos.models import (Lancamento, NotaFiscal, PrecoProduto, Programa, RegraLimite, TabelaPreco)
from pedidos.models import MembroEquipe, Produto
from trator.models import Configuracao, Equipamento, Manutencao, Servico, TipoServico
from trator import servicos as trator

from . import servicos


class Base(TestCase):
    def setUp(self):
        self.hoje = timezone.localdate()
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.direcao = self._equipe('direcao', 'direcao')
        self.administrativo = self._equipe('adm', 'administrativo')
        self.operador = self._equipe('ze', 'operador')
        self.tecnico = self._equipe('rt', 'tecnico')
        self.produto = Produto.objects.create(nome='Alface', unidade='maço')
        self.pnae = Programa.objects.get(sigla='PNAE Estadual')
        tabela = TabelaPreco.objects.create(nome='Geral', inicio=self.hoje - timedelta(days=400),
                                            fim=self.hoje + timedelta(days=400), taxa=D('10'))
        PrecoProduto.objects.create(tabela=tabela, produto=self.produto, preco=D('10'))
        self.ana = self._cooperado('Ana', 'CAF-1')
        self.beto = self._cooperado('Beto', 'CAF-2')
        for n in range(3, 21):  # o estatuto exige ao menos 20 associados (art. 3º, § 2º)
            self._cooperado(f'Socio{n}', f'CAF-{n}')
        Configuracao.objects.create(pk=1, taxa_deslocamento=D('40'))

    def _equipe(self, nome, perfil):
        user = User.objects.create_user(nome, password='x', is_staff=True)
        MembroEquipe.objects.create(user=user, perfil=perfil)
        return user

    def _cooperado(self, nome, caf):
        c = Cooperado.objects.create(user=User.objects.create_user(nome.lower(), password='x'), nome=nome)
        unidade = UnidadeProdutiva.objects.create(nome=f'Fam {nome}', caf_numero=caf)
        VinculoUnidade.objects.create(cooperado=c, unidade=unidade)
        Propriedade.objects.create(unidade=unidade, nome=f'Sítio {nome}')
        return c

    def pedido(self, cooperado=None, quantidade='100', dias=0, **extra):
        f, _ = fornecimentos.atribuir(cooperado=cooperado or self.ana, produto=self.produto, programa=self.pnae,
                                      data_entrega=self.hoje + timedelta(days=dias), quantidade=D(quantidade),
                                      usuario=self.admin, **extra)
        return f

    def vendido(self, quantidade='100', cooperado=None):
        f = self.pedido(cooperado, quantidade)
        fornecimentos.responder(f, 'confirmar')
        fornecimentos.registrar_entrega(f, f.quantidade_confirmada)
        fornecimentos.conferir(f, f.quantidade_entregue)
        return f

    def textos(self, user):
        return {i['texto']: i for g in servicos.pendencias(user) for i in g['itens']}


class PendenciasTests(Base):
    def test_sem_nada_parado(self):
        # Sem ninguém nos cargos do estatuto, a visão geral só lembra de cadastrá-los.
        self.assertEqual([g['area'] for g in servicos.pendencias(self.admin)], ['Cargos do estatuto'])
        sem_cargos = [g for g in servicos.pendencias(self.admin) if g['area'] != 'Cargos do estatuto']
        self.assertEqual(sem_cargos, [])

    def test_pedidos_aos_cooperados(self):
        antigo = self.pedido()
        from fornecimentos.models import Fornecimento
        Fornecimento.objects.filter(pk=antigo.pk).update(criado_em=timezone.now() - timedelta(days=3))
        ajuste = self.pedido(self.beto)
        fornecimentos.responder(ajuste, 'ajuste', quantidade=D('50'), justificativa='Só tenho metade')
        entregue = self.vendido()
        entregue.status = 'entregue'
        entregue.save()
        itens = self.textos(self.admin)
        self.assertEqual(itens['pedido sem resposta do cooperado há 2+ dias']['n'], 1)
        self.assertEqual(itens['ajuste pedido pelo cooperado, esperando você']['gravidade'], 'urgente')
        self.assertEqual(itens['entrega para conferir']['n'], 1)
        self.assertIn('?situacao=entregue', itens['entrega para conferir']['url'])

    def test_notas_e_limite(self):
        NotaFiscal.objects.create(cooperado=self.ana, numero='1', emissao=self.hoje, valor=D('10'),
                                  enviada_por=self.ana.user)
        RegraLimite.objects.create(programa=self.pnae, exercicio=self.hoje.year, limite=D('1000'))
        self.vendido('95')  # 950 de 1000: segundo alerta (90%)
        itens = self.textos(self.admin)
        self.assertEqual(itens['nota fiscal para conferir']['n'], 1)
        self.assertEqual(itens['CAF perto do limite de venda']['n'], 1)
        self.vendido('20')
        self.assertEqual(self.textos(self.admin)['CAF passou do limite de venda do ano']['gravidade'], 'urgente')

    def test_trator(self):
        trator_eq = Equipamento.objects.create(nome='Massey', horimetro=D('100'), revisao_a_cada=D('50'))
        grade = Equipamento.objects.create(nome='Grade', tipo='implemento')
        tipo = TipoServico.objects.create(nome='Lavração', valor_hora=D('100'))
        s = trator.solicitar(cooperado=self.ana, usuario=self.ana.user, tipo=tipo,
                             data_desejada=self.hoje, hora_desejada=time(9, 0), prioridade='urgente')
        Manutencao.objects.create(equipamento=grade, tipo='corretiva', inicio=self.hoje, descricao='Disco',
                                  registrado_por=self.admin)
        itens = self.textos(self.admin)
        self.assertEqual(itens['pedido de trator para agendar (1 urgente)']['gravidade'], 'urgente')
        self.assertIn('parado em manutenção: Grade', itens)
        # Quem não gere o trator não vê essas pendências.
        self.assertEqual([g for g in servicos.pendencias(self.operador)], [])

    def test_atendimento_e_cadastro(self):
        atendimento.abrir(cooperado=self.ana, usuario=self.ana.user, categoria='outro', assunto='Oi', texto='Preciso')
        DocumentoCooperado.objects.create(cooperado=self.ana, tipo='identidade', validade=self.hoje - timedelta(days=5),
                                          arquivo='x.pdf')
        itens = self.textos(self.administrativo)
        self.assertEqual(itens['solicitação com mensagem nova de cooperado']['n'], 1)
        self.assertEqual(itens['solicitação sem responsável']['n'], 1)
        self.assertTrue(any('vencido' in t for t in itens))

    def test_cada_perfil_ve_so_o_seu(self):
        atendimento.abrir(cooperado=self.ana, usuario=self.ana.user, categoria='outro', assunto='Oi', texto='Preciso')
        self.pedido()
        from fornecimentos.models import Fornecimento
        Fornecimento.objects.update(criado_em=timezone.now() - timedelta(days=5))
        areas = lambda u: {g['area'] for g in servicos.pendencias(u)}
        self.assertEqual(areas(self.admin), {'Pedidos aos cooperados', 'Atendimento', 'Cargos do estatuto'})
        self.assertEqual(areas(self.tecnico), set(), 'o técnico só vê o caderno')


class TelasTests(Base):
    def test_acesso(self):
        for user, esperado in ((self.admin, 200), (self.direcao, 200), (self.administrativo, 200),
                               (self.operador, 403), (self.tecnico, 403)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse('visao_geral')).status_code, esperado, user)
        self.client.force_login(self.ana.user)
        self.assertEqual(self.client.get(reverse('visao_geral')).status_code, 403)

    def test_dinheiro_so_para_direcao_e_administrador(self):
        self.vendido('100')
        for user, ve in ((self.admin, True), (self.direcao, True), (self.administrativo, False)):
            self.client.force_login(user)
            self.assertEqual('vendido em' in self.client.get(reverse('visao_geral')).content.decode(), ve, user)
            self.assertEqual(self.client.get(reverse('gestao_numeros')).status_code, 200 if ve else 403, user)

    def test_numeros(self):
        a, b = self.vendido('100'), self.vendido('50', self.beto)
        Lancamento.objects.create(cooperado=self.ana, data=self.hoje, tipo='repasse', valor=D('300'),
                                  descricao='PIX', criado_por=self.admin)
        Lancamento.objects.create(cooperado=self.beto, data=self.hoje, tipo='adiantamento', valor=D('900'),
                                  descricao='Adiantamento', criado_por=self.admin)
        n = servicos.numeros(self.hoje.year)
        self.assertEqual((n['bruto'], n['taxa'], n['liquido']), (D('1500.00'), D('150.00'), D('1350.00')))
        self.assertEqual(n['a_repassar'], D('600.00'), 'Ana: 900 − 300; Beto está negativo e não entra')
        self.assertEqual([d['cooperado'] for d in n['devedores']], [self.beto])
        self.assertEqual(n['por_programa'][0][0], self.pnae)
        self.assertEqual(n['por_cooperado'][0][0], self.ana)
        self.assertEqual(n['por_produto'][0][1]['quantidade'], D('150'))
        self.assertEqual(sum(m['bruto'] for m in n['meses']), D('1500.00'))
        self.assertEqual(servicos.numeros(self.hoje.year, self.hoje.month)['meses'], [])

        self.client.force_login(self.direcao)
        pagina = self.client.get(reverse('gestao_numeros'), {'ano': self.hoje.year})
        self.assertContains(pagina, 'R$ 1.500,00')
        self.assertContains(pagina, 'saldo negativo')
        self.assertEqual(self.client.get(reverse('gestao_numeros'), {'ano': 'x'}).status_code, 404)
        self.assertEqual(self.client.get(reverse('gestao_numeros'), {'mes': '13'}).status_code, 404)

    def test_trator_a_receber(self):
        eq = Equipamento.objects.create(nome='M', horimetro=D('1'))
        tipo = TipoServico.objects.create(nome='L', valor_hora=D('100'))
        s = trator.solicitar(cooperado=self.ana, usuario=self.ana.user, tipo=tipo, data_desejada=self.hoje,
                             hora_desejada=time(9, 0))
        Servico.objects.filter(pk=s.pk).update(status='conferido', cobranca='a_parte', horimetro_inicial=D('1'),
                                               horimetro_final=D('3'), valor_hora=D('100'),
                                               taxa_deslocamento=D('40'), conferido_em=timezone.now())
        self.assertEqual(servicos.numeros(self.hoje.year)['trator_a_receber'], D('240.00'))

    def test_menu(self):
        self.client.force_login(self.administrativo)
        self.assertContains(self.client.get(reverse('visao_geral')), 'Visão geral</a>')
        self.client.force_login(self.tecnico)
        self.assertNotContains(self.client.get(reverse('caderno')), 'Visão geral</a>')


class FinanceiroNaVisaoGeralTests(Base):
    def test_pendencias_financeiras(self):
        from financeiro.models import Categoria, Conta, LinhaExtrato, Movimento
        conta = Conta.objects.create(nome='Banco', saldo_inicial=D('100'), data_saldo=self.hoje - timedelta(days=30))
        luz = Categoria.objects.get(nome='Energia, água e internet')
        for dias, valor in ((-5, '200'), (3, '50')):
            Movimento.objects.create(tipo='despesa', descricao='Conta', categoria=luz, valor=D(valor),
                                     data=self.hoje + timedelta(days=dias), criado_por=self.admin)
        LinhaExtrato.objects.create(conta=conta, data=self.hoje, descricao='Tarifa', valor=D('-9'), id_externo='x')
        itens = self.textos(self.direcao)
        self.assertEqual(itens['conta a pagar vencida (R$ 200,00)']['gravidade'], 'urgente')
        self.assertIn('conta vence nos próximos 7 dias (R$ 50,00)', itens)
        self.assertIn('linha do extrato do banco para conciliar', itens)
        self.assertTrue(any('o caixa deve ficar negativo' in t for t in itens), 'saldo de 100 não cobre 250')
        self.assertFalse(any('conta' in t for t in self.textos(self.administrativo)), 'administrativo não vê o financeiro')
