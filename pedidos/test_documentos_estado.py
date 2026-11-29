import tempfile
from datetime import date
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from assistente import servico
from assistente.models import Sugestao

from . import documentos_estado as de
from .models import Chamada, Cliente, ClienteProduto, Contrato, ItemPedido, MembroEquipe, Pedido, Produto

CONTRATO = {'escola': 'E. E. E. MÉDIO OSVALDO CAMARGO', 'cnpj': '92.941.681/0001-00', 'chamada': '02/2026',
            'semestre': 2, 'valor_total': 1999.0, 'itens': [
                {'produto': 'Aipim descascado', 'unidade': 'kg', 'quantidade': 100, 'preco': 10.5, 'total': 1050},
                {'produto': 'Alface', 'unidade': 'un', 'quantidade': 100, 'preco': 4.29, 'total': 429},
                {'produto': 'Pêssego', 'unidade': 'kg', 'quantidade': 50, 'preco': 9.8, 'total': 490},
                {'produto': 'Manga', 'unidade': 'kg', 'quantidade': None, 'preco': 11, 'total': None}]}
AF = {'escola': 'Escola estadual de Ensino Médio Osvaldo Camargo', 'cnpj': '92.941.681/0001-00', 'numero': '3/2026',
      'emissao': '2026-10-19', 'entrega': None, 'itens': [
          {'produto': 'Aipim descascado', 'unidade': 'kg', 'quantidade': 15, 'preco': 10.5, 'total': 157.5},
          {'produto': 'Alface', 'unidade': 'u n', 'quantidade': 30, 'preco': 4.29, 'total': 128.7}]}


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='estado-teste-'), ASSISTENTE_SINCRONO=True)
class DocumentosEstadoTests(TestCase):
    def setUp(self):
        self.adm = User.objects.create_user('adm', password='x', is_staff=True)
        MembroEquipe.objects.create(user=self.adm, perfil='administrativo')
        self.colegio = Cliente.objects.create(user=User.objects.create_user('osvaldo'), nome='EEEM Osvaldo Camargo',
                                              documento='92941681000100')
        self.outro = Cliente.objects.create(user=User.objects.create_user('anita'), nome='EEEF Anita Garibaldi')
        self.chamada = Chamada.objects.create(nome='Chamada Pública 02/2026', inicio=date(2026, 7, 1), fim=date(2026, 12, 31))
        self.c1 = Chamada.objects.create(nome='Chamada Pública 01/2026', inicio=date(2026, 2, 1), fim=date(2026, 6, 30))
        Contrato.objects.create(cliente=self.outro, chamada=self.chamada, inicio=date(2026, 7, 1), fim=date(2026, 12, 31))
        self.aipim = Produto.objects.create(nome='Aipim', unidade='kg', preco_padrao=D('10.5'))
        self.alface = Produto.objects.create(nome='Alface', unidade='un', preco_padrao=D('4.29'))

    def receber(self, tipo, saida, nome='doc.txt'):
        with mock.patch.object(servico, 'chamar', return_value=saida):
            return de.receber(tipo, nome, b'texto do documento lido', self.adm)

    def test_contrato_vira_rascunho_e_cotas(self):
        doc = self.receber(de.CONTRATO, CONTRATO)
        self.assertEqual(doc.sugestao.status, Sugestao.PRONTA, doc.sugestao.erro)
        r = doc.sugestao.saida
        self.assertEqual((r['cliente_id'], r['chamada_id'], r['contrato_id']), (self.colegio.pk, self.chamada.pk, None))
        self.assertEqual([i['produto_nome'] for i in r['itens']], ['Aipim', 'Alface', None], 'linha sem quantidade sai')
        self.assertTrue(any('não bate' in a for a in r['avisos']), 'soma 1969 × contrato 1999')
        self.assertTrue(any('sem produto' in a for a in r['avisos']))
        pessego = Produto.objects.create(nome='Pêssego fresco')
        contrato, feitos = de.gravar_cotas(doc, self.adm, cliente=self.colegio, chamada=self.chamada,
                                           escolhas={2: pessego})
        self.assertEqual(feitos, 3, 'a pessoa escolheu o produto da linha não identificada')
        cota = ClienteProduto.objects.get(contrato=contrato, produto=self.aipim)
        self.assertEqual((cota.quantidade_total, cota.preco), (D('100'), D('10.5')))
        self.assertTrue(contrato.arquivo, 'guarda o contrato lido')
        with self.assertRaisesMessage(ValidationError, 'já foi aplicado'):
            de.gravar_cotas(doc, self.adm, contrato=contrato)

    def test_af_compara_com_o_pedido_e_anexa(self):
        contrato = Contrato.objects.create(cliente=self.colegio, chamada=self.chamada, inicio=date(2026, 7, 1),
                                           fim=date(2026, 12, 31))
        pedido = Pedido.objects.create(cliente=self.colegio, data_entrega=date(2026, 10, 26))
        ItemPedido.objects.create(pedido=pedido, produto=self.aipim, quantidade=D('15'), preco=D('10.5'))
        ItemPedido.objects.create(pedido=pedido, produto=self.alface, quantidade=D('20'), preco=D('4.29'))
        doc = self.receber(de.AF, AF)
        r = doc.sugestao.saida
        self.assertEqual(r['pedido_id'], pedido.pk, 'primeiro pedido até 3 semanas depois da emissão')
        self.assertEqual({l['produto']: l['igual'] for l in r['comparacao']}, {'Aipim': True, 'Alface': False})
        self.assertTrue(any('diferenças' in a for a in r['avisos']))
        de.anexar_af(doc, self.adm, pedido)
        pedido.refresh_from_db()
        self.assertEqual(pedido.af_numero, '3/2026')
        self.assertTrue(pedido.af_arquivo)
        self.assertEqual(pedido.itens.get(produto=self.alface).quantidade, D('20'), 'quantidades não mudam')

    def test_cnpj_da_secretaria_nao_identifica_colegio(self):
        Cliente.objects.filter(pk=self.outro.pk).update(documento='92941681000100')
        saida = {**CONTRATO, 'escola': 'E.E.E.F. Prof Clotilde Rosa'}
        r = self.receber(de.CONTRATO, saida).sugestao.saida
        self.assertIsNone(r['cliente_id'], 'CNPJ igual para todos os colégios: não decide')

    def test_produto_parecido_nao_vira_outro(self):
        Produto.objects.create(nome='Couve')
        Produto.objects.create(nome='Moranga')
        self.assertEqual(de.achar_produto('Couve Flor')[0], None)
        self.assertEqual(de.achar_produto('Morango')[0], None)
        self.assertEqual(de.achar_produto('Moranga descascada')[0].nome, 'Moranga')
        self.assertEqual(de.achar_produto('Alface u n')[0], self.alface)

    def test_colegio_pelo_nome_sem_cnpj(self):
        saida = {**CONTRATO, 'cnpj': None, 'escola': 'Escola Estadual de Ensino Fundamental Anita Garibaldi'}
        r = self.receber(de.CONTRATO, saida).sugestao.saida
        self.assertEqual((r['cliente_id'], r['contrato_id']), (self.outro.pk, Contrato.objects.get(cliente=self.outro).pk))

    def test_assistente_fora_do_ar_e_imagem(self):
        with mock.patch.object(servico, 'chamar', side_effect=servico.Indisponivel('Assistente fora do ar.')):
            doc = de.receber(de.AF, 'af.txt', b'texto da af', self.adm)
        self.assertEqual(de.situacao(doc), Sugestao.ERRO)
        with self.assertRaisesMessage(ValidationError, 'imagem'):
            de.receber(de.AF, 'af.pdf', b'nao e um pdf', self.adm)

    def test_tela(self):
        self.client.force_login(self.adm)
        with mock.patch.object(servico, 'chamar', return_value=CONTRATO):
            r = self.client.post(reverse('documentos_estado'), {
                'acao': 'receber', 'tipo': de.CONTRATO, 'arquivos': [SimpleUploadedFile('c.txt', b'contrato do colegio com a cooperativa')]}, follow=True)
        self.assertContains(r, 'Gravar cotas')
        self.assertContains(r, 'EEEM Osvaldo Camargo')
        self.client.force_login(self.colegio.user)
        self.assertEqual(self.client.get(reverse('documentos_estado')).status_code, 403)

    def test_situacao_ao_vivo_em_json(self):
        doc = self.receber(de.CONTRATO, CONTRATO)
        self.client.force_login(self.adm)
        r = self.client.get(reverse('documentos_estado'), {'situacao': '1'})
        self.assertEqual(r.json(), {'docs': {str(doc.pk): 'pronta'}})
        self.assertNotContains(self.client.get(reverse('documentos_estado')), 'http-equiv="refresh"')
