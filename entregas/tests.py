import json
from datetime import date
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
import tempfile

from django.test import TestCase, override_settings

from pedidos import servicos as pedidos
from pedidos.models import Chamada, Cliente, ClienteProduto, Contrato, ItemPedido, MembroEquipe, Pedido, Produto
from pedidos.tests import ENTREGA, QUARTA_21H59, em

from . import qr, servicos
from .models import EntregaEscola, Ocorrencia, Rota, Viagem


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='entregas-teste-'))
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
        m = servicos.movimento_da_viagem(v)
        self.assertEqual((m.valor, m.categoria.chave, m.data_pagamento), (D('150'), 'fretes', None), 'conta a pagar')
        from financeiro.models import Conta
        conta = Conta.objects.create(nome='Sicredi teste')
        with self.assertRaisesMessage(ValidationError, 'Marque as viagens'):
            servicos.pagar(self.ze, self.equipe, date(2026, 10, 30), [], conta)
        servicos.pagar(self.ze, self.equipe, date(2026, 10, 30), [v], conta, 'PIX')
        m.refresh_from_db()
        self.assertEqual((m.data_pagamento, m.conta), (date(2026, 10, 30), conta))
        self.assertEqual(servicos.extrato(self.ze, date(2026, 10, 1), date(2026, 10, 31))['saldo'], D('0'))
        self.assertEqual(servicos.viagens_a_pagar(self.ze), [])
        with self.assertRaisesMessage(ValidationError, 'não está em aberto'):
            servicos.pagar(self.ze, self.equipe, date(2026, 10, 30), [v], conta)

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


def _pdf_escaneado(paginas=2):
    """PDF como o do scanner: cada página é uma imagem."""
    import io
    from PIL import Image
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    saida = io.BytesIO()
    c = canvas.Canvas(saida, pagesize=A4)
    for n in range(paginas):
        img = Image.new('RGB', (850, 1200), (255, 255, 255 - n * 40))
        c.drawImage(ImageReader(img), 0, 0, width=A4[0], height=A4[1])
        c.showPage()
    c.save()
    return saida.getvalue()


class RecibosEscaneadosTests(Base):
    def test_lote_separa_paginas_e_anexa_pelo_qr_ou_a_mao(self):
        from . import escaneados
        from .models import PaginaRecibo
        conteudo = _pdf_escaneado(3)
        lote, novo = escaneados.receber('scanner.pdf', conteudo, self.equipe)
        self.assertEqual((novo, lote.paginas), (True, 3))
        self.assertEqual(escaneados.receber('outro-nome.pdf', conteudo, self.equipe), (lote, False), 'mesmo arquivo')
        p1, p2, p3 = lote.paginas_do_lote.all()
        self.assertTrue(p1.arquivo.name.endswith('.pdf') and p1.imagem.name.endswith('.jpg'))
        pedido = self.pedidos[self.escolas[0].pk]
        with self.assertRaisesMessage(ValidationError, 'não é um código válido'):
            escaneados.anexar(p1, self.equipe, codigo=f'E{pedido.pk}-0000000000')
        escaneados.anexar(p1, self.equipe, codigo=qr.endereco(pedido))
        p1.refresh_from_db()
        self.assertEqual((p1.pedido, p1.como, p1.status), (pedido, 'qr', PaginaRecibo.ANEXADA))
        escaneados.anexar(p2, self.equipe, pedido=self.pedidos[self.escolas[2].pk])
        with self.assertRaisesMessage(ValidationError, 'Diga por que'):
            escaneados.descartar(p3, self.equipe, '')
        escaneados.descartar(p3, self.equipe, 'página em branco')
        foto, _ = escaneados.receber('foto.jpg', p1.imagem.open('rb').read(), self.equipe)
        self.assertEqual(foto.paginas, 1)

    def test_escola_ve_so_o_que_e_dela(self):
        from . import escaneados
        lote, _ = escaneados.receber('scanner.pdf', _pdf_escaneado(2), self.equipe)
        p1, p2 = lote.paginas_do_lote.all()
        escaneados.anexar(p1, self.equipe, pedido=self.pedidos[self.escolas[0].pk])
        self.client.force_login(self.escolas[0].user)
        self.assertEqual(self.client.get(f'/entregas/recibo-assinado/{p1.pk}/').status_code, 200)
        self.assertEqual(self.client.get(f'/entregas/recibo-assinado/{p2.pk}/').status_code, 404, 'não anexada')
        self.assertEqual(self.client.get(f'/entregas/recibo-assinado/{p1.pk}/imagem/').status_code, 404)
        self.client.force_login(self.escolas[2].user)
        self.assertEqual(self.client.get(f'/entregas/recibo-assinado/{p1.pk}/').status_code, 404, 'de outra escola')
        pedido_alheio = self.pedidos[self.escolas[0].pk]
        self.assertEqual(self.client.get(f'/entregas/escola/guia/{pedido_alheio.pk}/').status_code, 404)

    def test_telas_da_equipe(self):
        from . import escaneados
        lote, _ = escaneados.receber('scanner.pdf', _pdf_escaneado(1), self.equipe)
        self.client.force_login(self.equipe)
        self.assertContains(self.client.get(f'/entregas/equipe/recibos-assinados/{lote.pk}/'), 'Lendo o QR')
        pg = lote.paginas_do_lote.get()
        pedido = self.pedidos[self.escolas[2].pk]
        r = self.client.post(f'/entregas/equipe/recibos-assinados/{lote.pk}/',
                             {'acao': 'anexar', f'codigo_{pg.pk}': qr.codigo(pedido)})
        self.assertEqual(r.status_code, 302)
        pg.refresh_from_db()
        self.assertEqual(pg.pedido, pedido)
        self.assertEqual(self.client.get(f'/entregas/equipe/recibos-assinados/{lote.pk}/original/').status_code, 200)
        self.assertEqual(self.client.get('/entregas/equipe/recibos-assinados/').status_code, 200)


class ExtratoEscolaTests(Base):
    def test_extrato_com_entrega_nota_recibo_e_ocorrencia(self):
        from fiscal.models import PRODUCAO, SAIDA, Nota, Participante, RegraFiscal
        from . import escaneados
        v = servicos.abrir_viagem(self.rota, ENTREGA)
        e2 = v.entregas.get(pedido=self.pedidos[self.escolas[2].pk])
        servicos.confirmar(e2, self.ze.user, codigo=qr.codigo(e2.pedido), entregue=True,
                           quantidades={str(self.tomate.pk): '4'}, ocorrencias=[], gps='ok', latitude='-29.9',
                           longitude='-50.9')
        escola = self.escolas[2]
        part = Participante.objects.create(nome=escola.nome, documento='92941681000100', logradouro='R', bairro='C',
                                           codigo_municipio='4309209', municipio='Gravataí', cep='94000000')
        nota = Nota.objects.create(tipo=SAIDA, regra=RegraFiscal.objects.get(tipo=SAIDA), participante=part,
                                   ambiente=PRODUCAO, serie=1, numero=321, status=Nota.AUTORIZADA, pedido=e2.pedido,
                                   valor_total=D('45'), xml_autorizado='<nfeProc/>')
        lote, _ = escaneados.receber('s.pdf', _pdf_escaneado(1), self.equipe)
        escaneados.anexar(lote.paginas_do_lote.get(), self.equipe, pedido=e2.pedido)
        self.client.force_login(escola.user)
        r = self.client.get('/entregas/escola/documentos/?de=2026-10-01&ate=2026-10-31')
        self.assertContains(r, 'NF-e 321')
        self.assertContains(r, 'Recibo assinado')
        self.assertContains(r, 'Falta de produto')
        r = self.client.get('/entregas/escola/documentos/?de=2026-10-01&ate=2026-10-31&pdf=1')
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertEqual(self.client.get(f'/entregas/escola/nota/{nota.pk}/xml/').content, b'<nfeProc/>')
        self.client.force_login(self.escolas[0].user)
        self.assertEqual(self.client.get(f'/entregas/escola/nota/{nota.pk}/xml/').status_code, 404, 'nota de outra escola')

    def test_nota_agrupada_aparece_para_a_escola(self):
        from fiscal.models import PRODUCAO, SAIDA, Nota, Participante, RegraFiscal
        escola = self.escolas[2]
        part = Participante.objects.create(nome=escola.nome, documento='92941681000100', logradouro='R', bairro='C',
                                           codigo_municipio='4309209', municipio='Gravataí', cep='94000000')
        nota = Nota.objects.create(tipo=SAIDA, regra=RegraFiscal.objects.get(tipo=SAIDA), participante=part,
                                   ambiente=PRODUCAO, serie=1, numero=555, status=Nota.AUTORIZADA,
                                   valor_total=D('45'), xml_autorizado='<nfeProc/>')
        nota.pedidos.set([self.pedidos[escola.pk]])
        self.client.force_login(escola.user)
        self.assertContains(self.client.get('/entregas/escola/documentos/?de=2026-10-01&ate=2026-10-31'), 'NF-e 555')
        self.assertEqual(self.client.get(f'/entregas/escola/nota/{nota.pk}/xml/').status_code, 200)


class ContestacaoTests(Base):
    def test_escola_contesta_equipe_responde_e_aparece_no_extrato(self):
        v = servicos.abrir_viagem(self.rota, ENTREGA)
        e2 = v.entregas.get(pedido=self.pedidos[self.escolas[2].pk])
        servicos.confirmar(e2, self.ze.user, codigo=qr.codigo(e2.pedido), entregue=True,
                           quantidades={str(self.alface.pk): '7'}, ocorrencias=[], gps='ok', latitude='-29.9',
                           longitude='-50.9')
        escola = self.escolas[2]
        with self.assertRaisesMessage(ValidationError, 'explique'):
            servicos.dar_ciencia(escola, escola.user, Ocorrencia.objects.all(), '', contestar=True)
        self.client.force_login(escola.user)
        r = self.client.post('/entregas/escola/', {'ocorrencia': [o.pk for o in Ocorrencia.objects.all()],
                                                   'resposta': 'Recebemos as 10 alfaces, conferimos na hora.',
                                                   'contestar': '1'})
        self.assertEqual(r.status_code, 302)
        o = Ocorrencia.objects.get()
        self.assertTrue(o.contestada and o.ciencia_em)
        self.assertEqual(list(servicos.contestacoes_sem_resposta()), [o])
        from gerencial import servicos as gerencial
        self.assertIn('contestada', str(gerencial.pendencias(self.equipe)))
        self.client.force_login(self.equipe)
        self.assertContains(self.client.get('/entregas/equipe/ocorrencias/?filtro=contestadas'), 'Recebemos as 10')
        self.client.post('/entregas/equipe/ocorrencias/?filtro=contestadas',
                         {'ocorrencia': o.pk, 'texto': 'Conferimos a guia: faltaram 3. Vai na próxima.'})
        o.refresh_from_db()
        self.assertTrue(o.respondida_em)
        self.client.force_login(escola.user)
        self.assertContains(self.client.get('/entregas/escola/'), 'faltaram 3')
        self.assertContains(self.client.get('/entregas/escola/documentos/?de=2026-10-01&ate=2026-10-31'), 'faltaram 3')


class PrestacaoTests(Base):
    def test_zip_com_extrato_guias_recibo_nota_e_lista_do_que_falta(self):
        import io
        import zipfile
        from fiscal.models import PRODUCAO, SAIDA, Nota, Participante, RegraFiscal
        from . import escaneados
        escola = self.escolas[2]
        pedido = self.pedidos[escola.pk]
        part = Participante.objects.create(nome=escola.nome, documento='92941681000100', logradouro='R', bairro='C',
                                           codigo_municipio='4309209', municipio='Gravataí', cep='94000000')
        Nota.objects.create(tipo=SAIDA, regra=RegraFiscal.objects.get(tipo=SAIDA), participante=part, ambiente=PRODUCAO,
                            serie=1, numero=777, status=Nota.AUTORIZADA, pedido=pedido, valor_total=D('45'),
                            xml_autorizado='<nfeProc/>')
        lote, _ = escaneados.receber('s.pdf', _pdf_escaneado(1), self.equipe)
        escaneados.anexar(lote.paginas_do_lote.get(), self.equipe, pedido=pedido)
        self.client.force_login(escola.user)
        r = self.client.get('/entregas/escola/prestacao-de-contas/?de=2026-07-01&ate=2026-12-31')
        self.assertEqual(r['Content-Type'], 'application/zip')
        z = zipfile.ZipFile(io.BytesIO(b''.join(r.streaming_content)))
        nomes = z.namelist()
        self.assertIn('01-extrato.pdf', nomes)
        pasta = f'entregas/2026-10-26 pedido {pedido.pk}/'
        self.assertIn(pasta + 'guia de entrega.pdf', nomes)
        self.assertIn(pasta + 'recibo assinado p1.pdf', nomes)
        self.assertTrue(any(n.startswith('notas/777') and n.endswith('.xml') for n in nomes), nomes)
        leia = z.read('00-LEIA-ME.txt').decode()
        self.assertIn('sem AF', leia)
        self.assertIn('Contrato', leia)
        self.client.force_login(self.equipe)
        r = self.client.get(f'/entregas/equipe/prestacao-de-contas/?cliente={self.escolas[0].pk}&baixar=1'
                            '&de=2026-07-01&ate=2026-12-31')
        z = zipfile.ZipFile(io.BytesIO(b''.join(r.streaming_content)))
        self.assertIn('sem nota fiscal', z.read('00-LEIA-ME.txt').decode())


class NotaPeloEntregueTests(Base):
    def test_nota_usa_o_confirmado_e_avisa(self):
        from fiscal import servicos as fiscal
        from fiscal.models import Participante, RegraFiscal, SAIDA
        v = servicos.abrir_viagem(self.rota, ENTREGA)
        e2 = v.entregas.get(pedido=self.pedidos[self.escolas[2].pk])
        servicos.confirmar(e2, self.ze.user, codigo=qr.codigo(e2.pedido), entregue=True,
                           quantidades={str(self.alface.pk): '8', str(self.tomate.pk): '0'}, ocorrencias=[],
                           gps='ok', latitude='-29.9', longitude='-50.9')
        Participante.objects.create(nome='Colégio 2', documento='92941681000100', logradouro='R', bairro='C',
                                    codigo_municipio='4309209', municipio='Gravataí', cep='94000000',
                                    cliente=self.escolas[2])
        from pedidos.models import Pedido
        pedido = Pedido.objects.get(pk=e2.pedido_id)
        self.assertEqual(len(fiscal.diferencas_de_entrega([pedido])), 2)
        nota = fiscal.nota_do_pedido(pedido, RegraFiscal.objects.get(tipo=SAIDA), self.equipe)
        self.assertEqual([(i.produto.nome, i.quantidade) for i in nota.itens.all()], [('Alface', D('8'))],
                         'tomate entregue zero sai da nota')
        self.assertEqual(pedido.itens.get(produto=self.alface).quantidade, D('10'), 'o pedido não muda')
