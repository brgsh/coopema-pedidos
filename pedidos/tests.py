from datetime import date, datetime
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from . import prazo, servicos
from .auditoria import descrever, eventos_recentes
from .models import Cliente, ClienteProduto, ItemPedido, Pedido, Produto

SP = ZoneInfo('America/Sao_Paulo')
SEGUNDA = datetime(2026, 10, 19, 9, 0, tzinfo=SP)
QUARTA_21H59 = datetime(2026, 10, 21, 21, 59, tzinfo=SP)
QUARTA_22H = datetime(2026, 10, 21, 22, 0, tzinfo=SP)
QUINTA = datetime(2026, 10, 22, 10, 0, tzinfo=SP)
SEGUNDA_SEGUINTE = datetime(2026, 10, 26, 9, 0, tzinfo=SP)
ENTREGA = date(2026, 10, 26)


def em(momento):
    return mock.patch('pedidos.prazo.agora', return_value=momento)


class PrazoTests(TestCase):
    def test_janela_de_pedidos(self):
        self.assertTrue(prazo.pedidos_abertos(datetime(2026, 10, 19, 0, 0, tzinfo=SP)))
        self.assertTrue(prazo.pedidos_abertos(QUARTA_21H59))
        self.assertFalse(prazo.pedidos_abertos(QUARTA_22H))
        self.assertFalse(prazo.pedidos_abertos(QUINTA))
        self.assertFalse(prazo.pedidos_abertos(datetime(2026, 10, 25, 23, 59, tzinfo=SP)))

    def test_entrega_e_a_segunda_seguinte(self):
        self.assertEqual(prazo.entrega_atual(SEGUNDA), ENTREGA)
        self.assertEqual(prazo.entrega_atual(QUARTA_21H59), ENTREGA)
        self.assertEqual(prazo.entrega_atual(QUINTA), ENTREGA)
        self.assertEqual(prazo.entrega_atual(SEGUNDA_SEGUINTE), date(2026, 11, 2))

    def test_reabertura(self):
        self.assertEqual(prazo.reabertura(QUINTA), datetime(2026, 10, 26, 0, 0, tzinfo=SP))


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('maria', password='senha-de-teste-1', first_name='Maria')
        self.cliente = Cliente.objects.create(user=self.user, nome='Maria Silva', telefone='(51) 99999-0000')
        self.alface = Produto.objects.create(nome='Alface')
        self.tomate = Produto.objects.create(nome='Tomate')
        self.cp_alface = ClienteProduto.objects.create(
            cliente=self.cliente, produto=self.alface, quantidade_total=Decimal('10'), preco=Decimal('2.50'))
        self.cp_tomate = ClienteProduto.objects.create(
            cliente=self.cliente, produto=self.tomate, quantidade_total=Decimal('5'), preco=Decimal('4'))
        self.admin = User.objects.create_user('admin', password='senha-de-teste-2', is_staff=True, is_superuser=True)

    def pedir(self, **quantidades):
        ids = {'alface': self.alface.pk, 'tomate': self.tomate.pk}
        return servicos.salvar_pedido(self.cliente, {ids[k]: Decimal(v) for k, v in quantidades.items()})


class PedidoTests(Base):
    def test_cria_pedido_e_consome_saldo(self):
        with em(SEGUNDA):
            pedido, criado = self.pedir(alface='3', tomate='2')
        self.assertTrue(criado)
        self.assertEqual(pedido.data_entrega, ENTREGA)
        self.assertEqual(self.cp_alface.saldo(), Decimal('7'))
        self.assertEqual(pedido.total(), Decimal('15.50'))

    def test_nao_passa_do_saldo(self):
        with em(SEGUNDA), self.assertRaises(ValidationError):
            self.pedir(alface='10.01')
        self.assertFalse(Pedido.objects.exists())

    def test_bloqueado_fora_do_prazo(self):
        with em(QUARTA_22H), self.assertRaises(ValidationError):
            self.pedir(alface='1')

    def test_admin_ignora_prazo(self):
        with em(QUINTA):
            pedido, _ = servicos.salvar_pedido(self.cliente, {self.alface.pk: Decimal('1')}, ignorar_prazo=True)
        self.assertEqual(pedido.data_entrega, ENTREGA)

    def test_segundo_envio_altera_o_mesmo_pedido(self):
        with em(SEGUNDA):
            pedido, _ = self.pedir(alface='3', tomate='2')
            alterado, criado = self.pedir(alface='10')
        self.assertFalse(criado)
        self.assertEqual(alterado.pk, pedido.pk)
        self.assertEqual(Pedido.objects.count(), 1)
        # O saldo considera a quantidade que já estava no próprio pedido.
        self.assertEqual(list(alterado.itens.values_list('produto__nome', 'quantidade')), [('Alface', Decimal('10'))])
        self.assertEqual(self.cp_tomate.saldo(), Decimal('5'))

    def test_um_pedido_ativo_por_entrega_no_banco(self):
        with em(SEGUNDA):
            self.pedir(alface='1')
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pedido.objects.create(cliente=self.cliente, data_entrega=ENTREGA)

    def test_cancelar_devolve_saldo_e_permite_novo_pedido(self):
        with em(SEGUNDA):
            pedido, _ = self.pedir(alface='4')
            servicos.cancelar_pedido(pedido, 'Cliente desistiu da compra', self.user)
            self.assertEqual(self.cp_alface.saldo(), Decimal('10'))
            novo, criado = self.pedir(alface='2')
        self.assertTrue(criado)
        self.assertNotEqual(novo.pk, pedido.pk)

    def test_motivo_de_cancelamento(self):
        with em(SEGUNDA):
            pedido, _ = self.pedir(alface='1')
        for motivo in ('curto', 'x' * 251):
            with self.assertRaises(ValidationError):
                servicos.cancelar_pedido(pedido, motivo, self.user)

    def test_ler_quantidade(self):
        self.assertEqual(servicos.ler_quantidade('2,5'), Decimal('2.50'))
        self.assertEqual(servicos.ler_quantidade(''), Decimal('0'))
        for ruim in ('abc', '-1', 'nan', 'inf'):
            with self.assertRaises(ValidationError):
                servicos.ler_quantidade(ruim)


class ContratoTests(Base):
    def linhas(self, **por_produto):
        return [
            {'produto': p, **por_produto.get(p.nome, {'ativo': False, 'quantidade': '', 'preco': ''})}
            for p in (self.alface, self.tomate)
        ]

    def test_nao_desmarca_produto_com_pedido_ativo(self):
        with em(SEGUNDA):
            self.pedir(alface='1')
        linhas = self.linhas(Tomate={'ativo': True, 'quantidade': '5', 'preco': '4'})
        with self.assertRaises(ValidationError):
            servicos.atualizar_contratos(self.cliente, linhas)
        self.assertTrue(ClienteProduto.objects.filter(pk=self.cp_alface.pk).exists())

    def test_erro_em_uma_linha_nao_grava_nenhuma(self):
        linhas = self.linhas(
            Alface={'ativo': True, 'quantidade': '20', 'preco': '3'},
            Tomate={'ativo': True, 'quantidade': 'abc', 'preco': '4'},
        )
        with self.assertRaises(ValidationError):
            servicos.atualizar_contratos(self.cliente, linhas)
        self.cp_alface.refresh_from_db()
        self.assertEqual(self.cp_alface.quantidade_total, Decimal('10'))

    def test_desmarca_produto_sem_pedido(self):
        linhas = self.linhas(Alface={'ativo': True, 'quantidade': '10', 'preco': '2.50'})
        servicos.atualizar_contratos(self.cliente, linhas)
        self.assertFalse(ClienteProduto.objects.filter(pk=self.cp_tomate.pk).exists())


class TelasTests(Base):
    def test_cliente_faz_pedido_e_vai_para_historico(self):
        self.client.force_login(self.user)
        with em(SEGUNDA):
            resposta = self.client.post(reverse('painel'), {f'quantidade_{self.alface.pk}': '2,5'})
        self.assertRedirects(resposta, reverse('historico'))
        self.assertEqual(ItemPedido.objects.get().quantidade, Decimal('2.50'))

    def test_cliente_nao_ve_pedido_de_outro(self):
        outro = Cliente.objects.create(user=User.objects.create_user('joao', password='senha-de-teste-3'), nome='João')
        pedido = Pedido.objects.create(cliente=outro, data_entrega=ENTREGA)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('recibo_pdf', args=[pedido.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('cancelar_pedido', args=[pedido.pk])).status_code, 404)

    def test_cliente_nao_acessa_admin(self):
        self.client.force_login(self.user)
        for nome in ('admin_painel', 'clientes_lista', 'produtos_lista', 'equipe_lista', 'auditoria', 'relatorio_geral_xlsx'):
            self.assertNotEqual(self.client.get(reverse(nome)).status_code, 200, nome)

    def test_cliente_nao_cancela_pedido_ja_entregue(self):
        with em(SEGUNDA):
            pedido, _ = self.pedir(alface='1')
        self.client.force_login(self.user)
        with em(SEGUNDA_SEGUINTE):
            resposta = self.client.post(reverse('cancelar_pedido', args=[pedido.pk]), {'motivo': 'Quero cancelar este pedido'})
        self.assertRedirects(resposta, reverse('historico'))
        pedido.refresh_from_db()
        self.assertTrue(pedido.ativo)

    def test_logout(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('logout')).status_code, 405)
        self.assertRedirects(self.client.post(reverse('logout')), reverse('login'))
        self.assertRedirects(self.client.get(reverse('painel')), reverse('login') + '?next=' + reverse('painel'))

    def test_telas_abrem(self):
        with em(SEGUNDA):
            pedido, _ = self.pedir(alface='3', tomate='1')
            servicos.cancelar_pedido(pedido, 'Teste <b>& motivo</b> com símbolos', self.user)
            self.pedir(alface='1')
            self.client.force_login(self.user)
            for url in (reverse('painel'), reverse('historico'), reverse('recibo_pdf', args=[pedido.pk])):
                self.assertEqual(self.client.get(url).status_code, 200, url)

            self.client.force_login(self.admin)
            urls = [
                reverse('admin_painel'), reverse('auditoria'), reverse('trocar_senha'),
                reverse('clientes_lista'), reverse('clientes_lista') + '?q=maria&situacao=todos',
                reverse('cliente_novo'), reverse('cliente_editar', args=[self.cliente.pk]),
                reverse('produtos_lista'), reverse('produto_novo'), reverse('produto_editar', args=[self.alface.pk]),
                reverse('equipe_lista'), reverse('equipe_novo'), reverse('equipe_editar', args=[self.admin.pk]),
                reverse('admin_pedidos_cliente', args=[self.cliente.pk]),
                reverse('admin_novo_pedido', args=[self.cliente.pk]),
                reverse('relatorio_cliente_xlsx', args=[self.cliente.pk]),
                reverse('relatorio_geral_xlsx'), reverse('relatorio_geral_xlsx') + '?entrega=2026-10-26',
                reverse('recibo_pdf', args=[pedido.pk]), '/admin/', '/admin/pedidos/pedido/',
            ]
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.get(reverse('relatorio_geral_xlsx') + '?entrega=ontem').status_code, 404)


class AuditoriaTests(Base):
    def test_registra_quem_cancelou_e_o_que_mudou(self):
        self.client.force_login(self.user)
        with em(SEGUNDA):
            self.client.post(reverse('painel'), {f'quantidade_{self.alface.pk}': '2'})
            pedido = Pedido.objects.get()
            self.client.post(reverse('cancelar_pedido', args=[pedido.pk]), {'motivo': 'Mudança de planos na semana'})

        cancelamento = pedido.history.first()
        self.assertEqual(cancelamento.history_user, self.user)
        texto = descrever(cancelamento)
        self.assertEqual(texto['acao'], 'Alterou')
        self.assertIn('status: ativo → cancelado', texto['detalhes'])

        eventos = [descrever(r) for r in eventos_recentes()]
        self.assertTrue(any(e['alvo'].startswith('Item do pedido') for e in eventos))

    def test_senha_nao_vai_para_auditoria(self):
        self.user.set_password('outra-senha-123')
        self.user.save()
        self.assertFalse(hasattr(self.user.history.first(), 'password'))


class CadastrosTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def dados_cliente(self, **extra):
        dados = {
            'nome': 'José da Horta', 'usuario': 'jose.horta', 'senha': 'Cenoura4821',
            'telefone': '(51) 98888-7777', 'email': '', 'documento': '', 'endereco': 'Estrada Velha, 100',
            'observacoes': '',
            f'ativo_{self.alface.pk}': '1', f'quantidade_{self.alface.pk}': '20', f'preco_{self.alface.pk}': '',
        }
        dados.update(extra)
        return dados

    def test_cria_cliente_com_cotas_numa_tela_so(self):
        self.alface.preco_padrao = Decimal('3.10')
        self.alface.save()
        resposta = self.client.post(reverse('cliente_novo'), self.dados_cliente())
        self.assertRedirects(resposta, reverse('credenciais'), fetch_redirect_response=False)

        jose = Cliente.objects.get(nome='José da Horta')
        self.assertEqual(jose.user.username, 'jose.horta')
        self.assertTrue(jose.user.check_password('Cenoura4821'))
        self.assertFalse(jose.user.is_staff)
        cota = jose.contratos.get()
        self.assertEqual((cota.produto, cota.quantidade_total, cota.preco), (self.alface, Decimal('20'), Decimal('3.10')))

        # A senha aparece uma única vez, com link do WhatsApp.
        tela = self.client.get(reverse('credenciais'))
        self.assertContains(tela, 'Cenoura4821')
        self.assertContains(tela, 'https://wa.me/5551988887777')
        self.assertRedirects(self.client.get(reverse('credenciais')), reverse('clientes_lista'))

    def test_usuario_repetido_ou_senha_fraca(self):
        resposta = self.client.post(reverse('cliente_novo'), self.dados_cliente(usuario='maria', senha='123'))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, 'Este usuário já existe')
        self.assertContains(resposta, 'senha')
        self.assertFalse(Cliente.objects.filter(nome='José da Horta').exists())

    def test_erro_nas_cotas_nao_cria_o_cliente(self):
        resposta = self.client.post(reverse('cliente_novo'), self.dados_cliente(**{f'quantidade_{self.alface.pk}': 'abc'}))
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(User.objects.filter(username='jose.horta').exists())

    def test_edita_cliente_sem_mexer_na_senha(self):
        dados = self.dados_cliente(nome='Maria S. Souza', usuario='maria', **{
            f'ativo_{self.tomate.pk}': '1', f'quantidade_{self.tomate.pk}': '5', f'preco_{self.tomate.pk}': '4',
            f'quantidade_{self.alface.pk}': '10', f'preco_{self.alface.pk}': '2,50',
        })
        dados.pop('senha')
        resposta = self.client.post(reverse('cliente_editar', args=[self.cliente.pk]), dados)
        self.assertRedirects(resposta, reverse('clientes_lista'))
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.nome, 'Maria S. Souza')
        self.assertTrue(self.cliente.user.check_password('senha-de-teste-1'))

    def test_nova_senha_e_bloqueio(self):
        self.client.post(reverse('cliente_nova_senha', args=[self.cliente.pk]))
        senha = self.client.session['credenciais']['senha']
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(senha))

        self.client.post(reverse('cliente_acesso', args=[self.cliente.pk]))
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertFalse(self.client.login(username='maria', password=senha))

    def test_produto_desativado_some_do_pedido(self):
        resposta = self.client.post(reverse('produto_editar', args=[self.tomate.pk]), {
            'nome': 'Tomate', 'unidade': 'Caixa', 'preco_padrao': '4,50',
        })
        self.assertRedirects(resposta, reverse('produtos_lista'))
        self.tomate.refresh_from_db()
        self.assertEqual((self.tomate.unidade, self.tomate.preco_padrao, self.tomate.ativo), ('caixa', Decimal('4.50'), False))

        with em(SEGUNDA), self.assertRaises(ValidationError):
            self.pedir(tomate='1')
        self.client.force_login(self.user)
        with em(SEGUNDA):
            self.assertNotContains(self.client.get(reverse('painel')), 'Tomate')

    def test_produto_com_nome_repetido(self):
        resposta = self.client.post(reverse('produto_novo'), {'nome': ' alface ', 'unidade': 'kg', 'preco_padrao': '1', 'ativo': '1'})
        self.assertContains(resposta, 'Já existe um produto')

    def test_equipe(self):
        resposta = self.client.post(reverse('equipe_novo'), {
            'nome': 'Ana Gestora', 'usuario': 'ana', 'senha': 'Morango7781', 'email': 'ana@exemplo.com',
        })
        self.assertRedirects(resposta, reverse('credenciais'))
        ana = User.objects.get(username='ana')
        self.assertTrue(ana.is_staff)
        self.assertEqual(ana.get_full_name(), 'Ana Gestora')

        self.client.post(reverse('equipe_acesso', args=[self.admin.pk]))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active, 'ninguém pode bloquear o próprio acesso')

    def test_painel_resume_a_semana(self):
        outro = Cliente.objects.create(user=User.objects.create_user('joao', password='x-teste-1234'), nome='João')
        ClienteProduto.objects.create(cliente=outro, produto=self.alface, quantidade_total=5, preco=2)
        with em(SEGUNDA):
            self.pedir(alface='3')
            servicos.salvar_pedido(outro, {self.alface.pk: Decimal('2')})
            resposta = self.client.get(reverse('admin_painel'))
        separar = list(resposta.context['separar'])
        self.assertEqual(separar[0]['qtd_total'], Decimal('5'))
        self.assertEqual(separar[0]['valor'], Decimal('11.50'))
        self.assertEqual(list(resposta.context['sem_pedido']), [])

    def test_cliente_troca_a_propria_senha(self):
        self.client.force_login(self.user)
        resposta = self.client.post(reverse('trocar_senha'), {
            'old_password': 'senha-de-teste-1', 'new_password1': 'Beterraba-2026', 'new_password2': 'Beterraba-2026',
        })
        self.assertRedirects(resposta, reverse('inicio'), fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('Beterraba-2026'))

    def test_gerar_senha_passa_nos_validadores(self):
        from django.contrib.auth.password_validation import validate_password
        for _ in range(20):
            validate_password(servicos.gerar_senha(), self.user)


class SenhaProvisoriaTests(Base):
    def test_cliente_com_senha_provisoria_so_acessa_troca_de_senha(self):
        self.cliente.trocar_senha = True
        self.cliente.save()
        self.client.force_login(self.user)
        for url in (reverse('painel'), reverse('historico'), reverse('inicio')):
            self.assertRedirects(self.client.get(url), reverse('trocar_senha'), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse('trocar_senha')), 'Crie a sua senha')

        self.client.post(reverse('trocar_senha'), {
            'old_password': 'senha-de-teste-1', 'new_password1': 'Beterraba-2026', 'new_password2': 'Beterraba-2026',
        })
        self.cliente.refresh_from_db()
        self.assertFalse(self.cliente.trocar_senha)
        with em(SEGUNDA):
            self.assertEqual(self.client.get(reverse('painel')).status_code, 200)

    def test_senha_criada_pelo_admin_e_provisoria(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('cliente_nova_senha', args=[self.cliente.pk]))
        self.cliente.refresh_from_db()
        self.assertTrue(self.cliente.trocar_senha)
        self.assertIn('No primeiro acesso', self.client.get(reverse('credenciais')).context['texto'])


class ImportacaoTests(TestCase):
    def test_importa_uma_vez_so(self):
        from io import StringIO
        from django.core.management import call_command
        from pathlib import Path
        dados = Path(__file__).resolve().parent.parent / 'dados'
        for _ in range(2):
            call_command('importar_dados', produtos=dados / 'produtos.tsv', clientes=dados / 'clientes.tsv', stdout=StringIO())
        self.assertEqual(Produto.objects.count(), 40)
        self.assertEqual(Cliente.objects.count(), 41)

        escola = Cliente.objects.get(nome='E.E.E.M. DR. LUÍZ BASTOS DO PRADO')
        self.assertEqual(escola.user.username, 'luiz.bastos.prado')
        self.assertTrue(escola.user.check_password('pedidos0000'))
        self.assertTrue(escola.trocar_senha)
        self.assertEqual(escola.telefone, '(51) 3490-1386')
        self.assertIn('CEP 94075-100', escola.endereco)
        self.assertEqual(Produto.objects.get(nome='RÚCULA').unidade, 'maço')
