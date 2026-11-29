import json
from datetime import date
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase

from pedidos import servicos as pedidos
from pedidos.models import Chamada, Cliente, ClienteProduto, Contrato, ItemPedido, MembroEquipe, Pedido, Produto
from pedidos.tests import ENTREGA, QUARTA_21H59, em

from . import qr, servicos
from .models import EntregaEscola, Ocorrencia, Rota, Viagem


class Base(TestCase):
    def setUp(self):
        self.alface = Produto.objects.create(nome='Alface')
        self.tomate = Produto.objects.create(nome='Tomate')
        self.chamada = Chamada.objects.create(nome='2026', inicio=date(2026, 1, 1), fim=date(2026, 12, 31))
        self.escolas = []
        for n in range(3):
            u = User.objects.create_user(f'escola{n}', password='x')
            c = Cliente.objects.create(user=u, nome=f'Colégio {n}', endereco=f'Rua {n}, Gravataí')
            ct = Contrato.objects.create(cliente=c, chamada=self.chamada, inicio=date(2026, 1, 1), fim=date(2026, 12, 31))
            for p in (self.alface, self.tomate):
                ClienteProduto.objects.create(contrato=ct, cliente=c, produto=p, quantidade_total=D('100'), preco=D('3'))
            self.escolas.append(c)
        self.equipe = User.objects.create_user('equipe', password='x', is_staff=True)
        MembroEquipe.objects.create(user=self.equipe, perfil='administrativo')
        self.ze = servicos.cadastrar_entregador(nome='Zé do Frete', usuario_login='ze', senha='senha-boa-1')
        self.rota = Rota.objects.create(nome='Rota Norte', entregador=self.ze, valor_frete=D('150'))
        for c in reversed(self.escolas):  # ordem da rota: 2, 1, 0
            servicos.incluir_escola(self.rota, c, self.equipe)
        self.pedidos = {}
        for c in (self.escolas[0], self.escolas[2]):  # colégio 1 não pediu nesta semana
            p = Pedido.objects.create(cliente=c, data_entrega=ENTREGA)
            ItemPedido.objects.create(pedido=p, produto=self.alface, quantidade=D('10'), preco=D('3'))
            ItemPedido.objects.create(pedido=p, produto=self.tomate, quantidade=D('5'), preco=D('3'))
            self.pedidos[c.pk] = p

    def confirmar(self, entrega, **extra):
        base = {'codigo': qr.codigo(entrega.pedido), 'entregue': True, 'quantidades': {}, 'ocorrencias': [],
                'recebedor': 'Ana da cozinha', 'gps': 'ok', 'latitude': '-29.9', 'longitude': '-50.9', 'precisao': 8}
        base.update(extra)
        return servicos.confirmar(entrega, self.ze.user, **base)


class RotaTests(Base):
    def test_viagem_na_ordem_da_rota_sem_escola_que_nao_pediu(self):
        v = servicos.abrir_viagem(self.rota, ENTREGA)
        self.assertEqual([e.pedido.cliente.nome for e in v.entregas.all()], ['Colégio 2', 'Colégio 0'])
        self.assertEqual((v.entregador, v.valor_frete), (self.ze, D('150')))
        self.assertEqual(servicos.viagens_do_entregador(self.ze, ENTREGA), [v])
        # pedido novo entra; cancelado sai (se ainda pendente)
        novo = Pedido.objects.create(cliente=self.escolas[1], data_entrega=ENTREGA)
        self.pedidos[self.escolas[0].pk].status = Pedido.CANCELADO
        self.pedidos[self.escolas[0].pk].save()
        v = servicos.abrir_viagem(self.rota, ENTREGA)
        self.assertEqual([e.pedido for e in v.entregas.all()], [self.pedidos[self.escolas[2].pk], novo])

    def test_escola_so_numa_rota_e_ordem(self):
        outra = Rota.objects.create(nome='Sul')
        with self.assertRaisesMessage(ValidationError, 'já está em outra rota'):
            servicos.incluir_escola(outra, self.escolas[0], self.equipe)
        p = self.rota.paradas.get(cliente=self.escolas[0])
        servicos.mover(p, -5)
        self.assertEqual(self.rota.paradas.first().cliente, self.escolas[0])


class ConfirmacaoTests(Base):
    def setUp(self):
        super().setUp()
        self.v = servicos.abrir_viagem(self.rota, ENTREGA)
        self.e2, self.e0 = list(self.v.entregas.all())

    def test_qr_errado_e_de_outra_escola_sao_recusados(self):
        with self.assertRaisesMessage(ValidationError, 'não é da guia desta escola'):
            self.confirmar(self.e2, codigo=qr.codigo(self.e0.pedido))
        with self.assertRaisesMessage(ValidationError, 'não é da guia'):
            self.confirmar(self.e2, codigo='E%d-AAAAAAAAAA' % self.e2.pedido_id)
        self.assertEqual(qr.ler(qr.endereco(self.e2.pedido)), self.e2.pedido_id)
        outro = servicos.cadastrar_entregador(nome='Outro', usuario_login='outro', senha='senha-boa-2')
        with self.assertRaisesMessage(ValidationError, 'não é de uma rota sua'):
            servicos.confirmar(self.e2, outro.user, codigo=qr.codigo(self.e2.pedido), entregue=True,
                               quantidades={}, ocorrencias=[])

    def test_falta_e_sem_localizacao_viram_ocorrencias_e_travam_o_proximo_pedido(self):
        self.confirmar(self.e2, quantidades={str(self.alface.pk): '8'}, gps='recusado', latitude=None, longitude=None,
                       chave='k1')
        self.e2.refresh_from_db()
        self.assertEqual((self.e2.status, self.e2.gps, self.e2.latitude), ('entregue', 'recusado', None))
        tipos = sorted((o.tipo, o.produto_id, o.quantidade) for o in self.e2.ocorrencias.all())
        self.assertEqual(tipos, [('falta', self.alface.pk, D('2')), ('sem_gps', None, None)])
        self.confirmar(self.e2, chave='k1')  # reenvio da fila: não duplica
        self.assertEqual(Ocorrencia.objects.count(), 2)
        escola = self.escolas[2]
        with em(QUARTA_21H59), self.assertRaisesMessage(ValidationError, 'dê ciência'):
            pedidos.salvar_pedido(escola, {self.alface.pk: D('1')})
        pedidos.salvar_pedido(escola, {self.alface.pk: D('1')}, ignorar_prazo=True)  # a equipe pode
        self.assertEqual(servicos.dar_ciencia(escola, escola.user, Ocorrencia.objects.all(), 'Faltou mesmo'), 2)
        with em(QUARTA_21H59):
            pedidos.salvar_pedido(escola, {self.alface.pk: D('2')})

    def test_nao_entregue_exige_motivo_e_viagem_conclui(self):
        with self.assertRaisesMessage(ValidationError, 'marque o motivo'):
            self.confirmar(self.e2, entregue=False)
        self.confirmar(self.e2, entregue=False, ocorrencias=[{'tipo': 'fechada', 'descricao': 'Greve'}])
        self.assertEqual(Viagem.objects.get().status, Viagem.EM_ROTA)
        self.confirmar(self.e0)
        v = Viagem.objects.get()
        self.assertEqual(v.status, Viagem.CONCLUIDA)
        x = servicos.extrato(self.ze, date(2026, 10, 1), date(2026, 10, 31))
        self.assertEqual((x['viagens'], x['saldo']), (1, D('150')))
        servicos.pagar(self.ze, self.equipe, date(2026, 10, 30), '100', 'PIX')
        self.assertEqual(servicos.extrato(self.ze, date(2026, 10, 1), date(2026, 10, 31))['saldo'], D('50'))

    def test_aplicar_quantidades_ao_pedido(self):
        self.confirmar(self.e0, quantidades={str(self.tomate.pk): '4'})
        servicos.aplicar_quantidades(self.e0, self.equipe)
        self.assertEqual(self.e0.pedido.itens.get(produto=self.tomate).quantidade, D('4'))
        with self.assertRaisesMessage(ValidationError, 'já foram levadas'):
            servicos.aplicar_quantidades(self.e0, self.equipe)


class TelasTests(Base):
    def test_entregador_fila_e_equipe(self):
        v = servicos.abrir_viagem(self.rota, ENTREGA)
        e = v.entregas.first()
        self.client.force_login(self.ze.user)
        self.assertRedirects(self.client.get('/entregas/'), '/entregas/termo/')
        self.client.post('/entregas/termo/', {'resposta': 'aceito'})
        from unittest import mock
        with mock.patch('django.utils.timezone.localdate', return_value=ENTREGA):
            self.assertContains(self.client.get('/entregas/'), 'Rota Norte')
        r = self.client.get(f'/entregas/viagem/{v.pk}/')
        self.assertContains(r, qr.codigo(e.pedido))
        self.assertNotContains(r, 'latitude":')
        from pedidos.offline_testutils import login_offline
        login_offline(self.client, self.ze.user)
        r = self.client.post('/entregas/enviar/', {
            'chave': 'abc', 'entrega': e.pk, 'codigo': qr.codigo(e.pedido), 'entregue': '1',
            'quantidades': json.dumps({}), 'ocorrencias': '[]', 'recebedor': 'Ana', 'gps': 'ok',
            'latitude': '-29.95', 'longitude': '-50.99', 'precisao': '10', 'capturado_em': '2026-10-26T09:10:00-03:00'})
        self.assertEqual(r.json()['ok'], True, r.content)
        self.assertEqual(self.client.get('/entregas/equipe/').status_code, 403)
        self.assertRedirects(self.client.get('/entregas/r/' + qr.codigo(e.pedido) + '/'),
                             f'/entregas/viagem/{v.pk}/#e{e.pk}', fetch_redirect_response=False)
        self.client.defaults.clear()
        self.client.force_login(self.equipe)
        r = self.client.get('/entregas/equipe/?data=2026-10-26')
        self.assertContains(r, 'Colégio 2')
        self.assertEqual(self.client.get('/entregas/equipe/?data=2026-10-26&json=1').json()['pontos'][0]['escola'],
                         'Colégio 2')
        for url in ('/entregas/equipe/rotas/', f'/entregas/equipe/rotas/{self.rota.pk}/', '/entregas/equipe/entregadores/',
                    f'/entregas/equipe/entregadores/{self.ze.pk}/', '/entregas/equipe/ocorrencias/',
                    f'/entregas/equipe/entrega/{e.pk}/', f'/entregas/equipe/entregadores/{self.ze.pk}/?pdf=1'):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.client.force_login(self.escolas[2].user)
        self.assertEqual(self.client.get('/entregas/escola/').status_code, 200)
        self.assertEqual(self.client.get('/entregas/equipe/').status_code, 403)

    def test_guia_tem_qr(self):
        from pedidos.guias import gerar_guias_pdf
        pdf = gerar_guias_pdf([self.pedidos[self.escolas[0].pk]])
        self.assertTrue(pdf.startswith(b'%PDF'))
