import tempfile
from datetime import datetime, timedelta, timezone as tz
from decimal import Decimal as D

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from lxml import etree

from pedidos.models import Produto

from . import nfe
from .models import HOMOLOGACAO, PRODUCAO, Configuracao, ItemNota, Nota, Participante, ProdutoFiscal, RegraFiscal

CNPJ = '18028147000155'


def certificado_de_teste(cnpj=CNPJ, dias=365, senha=b'teste'):
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'COOPEMA TESTE:{cnpj}')])
    agora = datetime.now(tz.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(agora - timedelta(days=1))
            .not_valid_after(agora + timedelta(days=dias)).sign(chave, hashes.SHA256()))
    pfx = pkcs12.serialize_key_and_certificates(b'teste', chave, cert, None,
                                                serialization.BestAvailableEncryption(senha))
    arquivo = tempfile.NamedTemporaryFile(suffix='.pfx', delete=False)
    arquivo.write(pfx)
    arquivo.close()
    return arquivo.name


class ChaveTests(TestCase):
    def test_digito_do_exemplo_do_manual(self):
        self.assertEqual(nfe.digito_verificador('5206043300991100250655012000000780026730161'), '5')

    def test_chave_tem_44_digitos_e_dv(self):
        chave = nfe.chave_de_acesso(uf='RS', emissao=datetime(2026, 10, 29), cnpj=CNPJ, serie=1, numero=123,
                                    codigo_numerico='12345678')
        self.assertEqual(len(chave), 44)
        self.assertTrue(chave.startswith('432610' + CNPJ + '55001000000123' + '1' + '12345678'))
        self.assertEqual(chave[-1], nfe.digito_verificador(chave[:-1]))


class CertificadoTests(TestCase):
    def test_le_titular_cnpj_e_validade(self):
        c = nfe.carregar_certificado(certificado_de_teste(), 'teste')
        self.assertEqual(c.cnpj, CNPJ)
        self.assertEqual(nfe.conferir_certificado(c, CNPJ), [])

    def test_senha_errada_vencido_e_de_outro_cnpj(self):
        with self.assertRaisesMessage(ValidationError, 'senha errada'):
            nfe.carregar_certificado(certificado_de_teste(), 'errada')
        with self.assertRaisesMessage(ValidationError, 'não configurado'):
            nfe.carregar_certificado('', '')
        outro = nfe.carregar_certificado(certificado_de_teste(cnpj='11222333000181'), 'teste')
        self.assertIn('não do CNPJ da cooperativa', ' '.join(nfe.conferir_certificado(outro, CNPJ)))
        vencido = nfe.carregar_certificado(certificado_de_teste(), 'teste')
        self.assertIn('venceu', ' '.join(nfe.conferir_certificado(vencido, CNPJ, agora=vencido.validade + timedelta(days=1))))


class Base(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        cfg = Configuracao.atual()
        cfg.ie, cfg.telefone = '0960000000', '5134000000'
        cfg.save()
        self.certificado = nfe.carregar_certificado(certificado_de_teste(), 'teste')
        self.alface = Produto.objects.create(nome='Alface crespa', unidade='maço')
        ProdutoFiscal.objects.create(produto=self.alface, ncm='07051900', unidade='MC')
        self.escola = Participante.objects.create(
            nome='Escola Estadual Morungava', documento='92941681000100', logradouro='Rua A', numero='10',
            bairro='Centro', codigo_municipio='4309209', municipio='Gravataí', cep='94000000')
        self.venda = RegraFiscal.objects.get(tipo=1)
        self.entrada = RegraFiscal.objects.get(tipo=0)

    def nota(self, regra=None, participante=None, **extra):
        n = Nota.objects.create(tipo=(regra or self.venda).tipo, regra=regra or self.venda,
                                participante=participante or self.escola, ambiente=HOMOLOGACAO, criado_por=self.admin,
                                **extra)
        ItemNota.objects.create(nota=n, produto=self.alface, quantidade=D('30'), valor_unitario=D('3.5'))
        return n

    def preparar(self, nota):
        return nfe.preparar(nota, self.admin, certificado=self.certificado)


class EmissaoTests(Base):
    def test_nota_de_venda_assinada_passa_no_esquema_oficial(self):
        n = self.preparar(self.nota())
        self.assertEqual(n.status, Nota.PRONTA)
        self.assertEqual((n.serie, n.numero, n.valor_total), (1, 1, D('105.00')))
        raiz = etree.fromstring(n.xml.encode())
        self.assertEqual(nfe.validar(raiz), [])
        ns = {'n': nfe.NS, 'ds': 'http://www.w3.org/2000/09/xmldsig#'}
        self.assertEqual(raiz.find('n:infNFe', ns).get('Id'), 'NFe' + n.chave)
        self.assertEqual(raiz.findtext('n:infNFe/n:dest/n:xNome', namespaces=ns), nfe.NOME_HOMOLOGACAO)
        self.assertIsNotNone(raiz.find('ds:Signature', ns))
        self.assertEqual(raiz.findtext('n:infNFe/n:total/n:ICMSTot/n:vNF', namespaces=ns), '105.00')
        self.assertEqual(Configuracao.atual().proximo_numero, 2)

    def test_nota_de_entrada_do_produtor_com_referencia(self):
        produtor = Participante.objects.create(
            nome='Ana Produtora', documento='52998224725', indicador_ie=Participante.CONTRIBUINTE, ie='0123456789',
            logradouro='Estrada do Morungava', bairro='Morungava', codigo_municipio='4309209', municipio='Gravataí',
            cep='94251010')
        ref = '4326' + '0' * 39 + '1'
        n = self.preparar(self.nota(self.entrada, produtor, referencias=ref))
        raiz = etree.fromstring(n.xml.encode())
        self.assertEqual(nfe.validar(raiz), [])
        self.assertEqual(raiz.findtext('.//{%s}tpNF' % nfe.NS), '0')
        self.assertEqual(raiz.findtext('.//{%s}refNFe' % nfe.NS), ref)
        self.assertEqual(raiz.findtext('.//{%s}dest/{%s}CPF' % (nfe.NS, nfe.NS)), '52998224725')

    def test_icms_tributado_e_pis_cofins_com_aliquota(self):
        regra = RegraFiscal.objects.create(nome='Teste', tipo=1, natureza='Venda', cfop='5102', cst_icms='00',
                                           aliquota_icms=D('17'), cst_pis='01', aliquota_pis=D('1.65'), cst_cofins='01',
                                           aliquota_cofins=D('7.6'), pagamento='99', descricao_pagamento='Ordem bancária')
        n = self.preparar(self.nota(regra))
        raiz = etree.fromstring(n.xml.encode())
        self.assertEqual(nfe.validar(raiz), [])
        t = lambda tag: raiz.findtext(f'.//{{{nfe.NS}}}ICMSTot/{{{nfe.NS}}}{tag}')
        self.assertEqual((t('vBC'), t('vICMS'), t('vPIS'), t('vCOFINS')), ('105.00', '17.85', '1.73', '7.98'))

    def test_faltas_sao_avisadas_antes_de_numerar(self):
        sem_ncm = Produto.objects.create(nome='Couve')
        n = self.nota()
        ItemNota.objects.create(nota=n, produto=sem_ncm, quantidade=D('1'), valor_unitario=D('1'))
        with self.assertRaisesMessage(ValidationError, 'falta o NCM'):
            self.preparar(n)
        n.refresh_from_db()
        self.assertEqual(n.status, Nota.RASCUNHO)
        self.assertIsNone(n.numero)
        self.assertEqual(Configuracao.atual().proximo_numero, 1)

    def test_producao_exige_regra_conferida(self):
        cfg = Configuracao.atual()
        cfg.ambiente = PRODUCAO
        cfg.save()
        with self.assertRaisesMessage(ValidationError, 'conferida pela contadora'):
            self.preparar(self.nota())
        self.venda.conferida = True
        self.venda.save()
        n = self.preparar(self.nota())
        self.assertEqual(n.ambiente, PRODUCAO)
        self.assertIn('<xNome>Escola Estadual Morungava</xNome>', n.xml)

    def test_certificado_de_outro_cnpj_nao_assina(self):
        outro = nfe.carregar_certificado(certificado_de_teste(cnpj='11222333000181'), 'teste')
        with self.assertRaisesMessage(ValidationError, 'não do CNPJ'):
            nfe.preparar(self.nota(), self.admin, certificado=outro)

    def test_textos_sem_quebra_nem_espaco_duplo(self):
        self.escola.nome = 'Escola   com\nquebra'
        self.escola.save()
        cfg = Configuracao.atual()
        cfg.ambiente = PRODUCAO
        cfg.save()
        self.venda.conferida = True
        self.venda.save()
        n = self.preparar(self.nota(informacoes='Empenho\n123   de 2026'))
        self.assertIn('<xNome>Escola com quebra</xNome>', n.xml)
        self.assertIn('Empenho 123 de 2026', n.xml)


class GeracaoETelasTests(Base):
    def setUp(self):
        super().setUp()
        from datetime import date
        from cooperados.models import Cooperado, Propriedade, UnidadeProdutiva, VinculoUnidade
        from fornecimentos import servicos as fornecimentos
        from fornecimentos.models import NotaFiscal, PrecoProduto, Programa, TabelaPreco
        from pedidos.models import Cliente, ItemPedido, Pedido
        from django.utils import timezone
        hoje = timezone.localdate()
        cliente = Cliente.objects.create(user=User.objects.create_user('escola', password='x'), nome='Escola Estadual Morungava')
        self.escola.cliente = cliente
        self.escola.save()
        self.pedido = Pedido.objects.create(cliente=cliente, data_entrega=hoje, af_numero='AF-77')
        ItemPedido.objects.create(pedido=self.pedido, produto=self.alface, quantidade=D('20'), preco=D('4'))
        self.ana = Cooperado.objects.create(nome='Ana Produtora', cpf='52998224725')
        unidade = UnidadeProdutiva.objects.create(nome='Fam Ana', caf_numero='C1')
        VinculoUnidade.objects.create(cooperado=self.ana, unidade=unidade)
        Propriedade.objects.create(unidade=unidade, nome='Sítio')
        tabela = TabelaPreco.objects.create(nome='Geral', inicio=hoje - timedelta(days=5), fim=hoje + timedelta(days=5), taxa=D('10'))
        PrecoProduto.objects.create(tabela=tabela, produto=self.alface, preco=D('3.5'))
        f, _ = fornecimentos.atribuir(cooperado=self.ana, produto=self.alface, programa=Programa.objects.get(sigla='PNAE Estadual'),
                                      data_entrega=hoje, quantidade=D('10'), usuario=self.admin)
        fornecimentos.responder(f, 'confirmar')
        fornecimentos.registrar_entrega(f, f.quantidade_confirmada)
        fornecimentos.conferir(f, f.quantidade_entregue)
        self.entrega = f
        nf = NotaFiscal.objects.create(cooperado=self.ana, numero='55', emissao=hoje, valor=D('35'),
                                       chave='4326' + '1' * 40, enviada_por=self.admin)
        nf.fornecimentos.add(f)
        self.produtora = Participante.objects.create(
            nome='Ana Produtora', documento='52998224725', indicador_ie=Participante.CONTRIBUINTE, ie='0123456789',
            logradouro='Estrada', bairro='Morungava', codigo_municipio='4309209', municipio='Gravataí', cep='94251010',
            cooperado=self.ana)
        self.client.force_login(self.admin)

    def test_nota_de_venda_a_partir_do_pedido(self):
        from . import servicos
        n = servicos.nota_do_pedido(self.pedido, self.venda, self.admin)
        self.assertEqual((n.participante, n.itens.get().quantidade), (self.escola, D('20')))
        self.assertIn('AF AF-77', n.informacoes)
        with self.assertRaisesMessage(ValidationError, 'já tem nota'):
            servicos.nota_do_pedido(self.pedido, self.venda, self.admin)
        self.assertEqual(self.preparar(n).status, Nota.PRONTA)

    def test_nota_de_entrada_das_entregas_referencia_a_nota_do_produtor(self):
        from . import servicos
        self.assertEqual(list(servicos.entregas_sem_nota(self.ana)), [self.entrega])
        n = servicos.nota_de_entrada(self.ana, [self.entrega], self.entrada, self.admin)
        self.assertEqual(n.lista_de_referencias(), ['4326' + '1' * 40])
        self.assertEqual(list(servicos.entregas_sem_nota(self.ana)), [])
        with self.assertRaisesMessage(ValidationError, 'regra de entrada'):
            servicos.nota_de_entrada(self.ana, [self.entrega], self.venda, self.admin)
        self.assertEqual(self.preparar(n).status, Nota.PRONTA)

    def test_uma_contranota_para_varias_notas_do_produtor(self):
        from fornecimentos import servicos as fornecimentos
        from fornecimentos.models import NotaFiscal, Programa
        from . import servicos
        f2, _ = fornecimentos.atribuir(cooperado=self.ana, produto=self.alface,
                                       programa=Programa.objects.get(sigla='PNAE Estadual'),
                                       data_entrega=self.entrega.data_entrega + timedelta(days=1), quantidade=D('4'),
                                       usuario=self.admin)
        fornecimentos.responder(f2, 'confirmar')
        fornecimentos.registrar_entrega(f2, f2.quantidade_confirmada)
        fornecimentos.conferir(f2, f2.quantidade_entregue)
        talao = NotaFiscal.objects.create(cooperado=self.ana, numero='0012', serie='1', emissao=f2.data_entrega,
                                          valor=D('14'), enviada_por=self.admin, status=NotaFiscal.APROVADA)
        talao.fornecimentos.add(f2)
        eletronica = NotaFiscal.objects.get(numero='55')
        self.assertEqual(servicos.notas_do_produtor_sem_contranota(self.ana), [talao], 'a NF-e ainda não foi aprovada')
        eletronica.status = NotaFiscal.APROVADA
        eletronica.save()
        livres = servicos.notas_do_produtor_sem_contranota(self.ana)
        self.assertEqual(set(livres), {talao, eletronica})
        n, avisos = servicos.contranota_das_notas(self.ana, livres, self.entrada, self.admin)
        self.assertEqual(avisos, [])
        self.assertEqual(n.itens.count(), 2)
        self.assertEqual(n.lista_de_referencias(), ['4326' + '1' * 40])
        ref = n.referencias_produtor.get()
        self.assertEqual((ref.numero, ref.serie, ref.cpf, ref.ie, ref.modelo), (12, 1, '52998224725', '0123456789', '04'))
        self.assertEqual(servicos.notas_do_produtor_sem_contranota(self.ana), [], 'já estão na contranota')
        self.assertEqual(self.preparar(n).status, Nota.PRONTA)
        raiz = etree.fromstring(n.xml.encode())
        self.assertEqual(nfe.validar(raiz), [])
        self.assertEqual(len(raiz.findall(f'.//{{{nfe.NS}}}NFref')), 2)

    def test_uma_nota_para_varias_entregas_da_escola(self):
        from pedidos.models import Cliente, ItemPedido, Pedido
        from . import servicos
        cliente = self.pedido.cliente
        p2 = Pedido.objects.create(cliente=cliente, data_entrega=self.pedido.data_entrega + timedelta(days=7), af_numero='AF-78')
        ItemPedido.objects.create(pedido=p2, produto=self.alface, quantidade=D('5'), preco=D('4'))
        outra = Cliente.objects.create(user=User.objects.create_user('outra', password='x'), nome='Outra escola')
        p3 = Pedido.objects.create(cliente=outra, data_entrega=self.pedido.data_entrega)
        with self.assertRaisesMessage(ValidationError, 'mesma escola'):
            servicos.nota_dos_pedidos([self.pedido, p3], self.venda, self.admin)
        self.assertEqual(set(servicos.pedidos_sem_nota(cliente)), {self.pedido, p2})
        n = servicos.nota_dos_pedidos([p2, self.pedido], self.venda, self.admin)
        self.assertEqual([(i.produto, i.quantidade) for i in n.itens.all()], [(self.alface, D('25'))])
        self.assertIn('AF AF-77', n.informacoes)
        self.assertIn('AF AF-78', n.informacoes)
        self.assertEqual((n.pedido, n.entrega_em, set(n.pedidos.all())), (None, p2.data_entrega, {self.pedido, p2}))
        self.assertEqual(list(servicos.pedidos_sem_nota(cliente)), [])
        with self.assertRaisesMessage(ValidationError, 'já tem nota'):
            servicos.nota_do_pedido(p2, self.venda, self.admin)
        self.assertEqual(self.preparar(n).status, Nota.PRONTA)
        self.assertEqual(nfe.validar(etree.fromstring(n.xml.encode())), [])
        r = self.client.get('/nota-dos-pedidos/?cliente=%d' % cliente.pk)
        self.assertContains(r, 'Nenhuma entrega desta escola sem nota')

    def test_contranota_recusa_nota_sem_entrega_ligada(self):
        from fornecimentos.models import NotaFiscal
        from . import servicos
        solta = NotaFiscal.objects.create(cooperado=self.ana, numero='99', serie='1', emissao=self.entrega.data_entrega,
                                          valor=D('1'), enviada_por=self.admin, status=NotaFiscal.APROVADA)
        with self.assertRaisesMessage(ValidationError, 'sem entrega ligada'):
            servicos.contranota_das_notas(self.ana, [solta], self.entrada, self.admin)

    def test_telas(self):
        from django.urls import reverse
        for nome, args in (('fiscal_notas', []), ('fiscal_nota_nova', []), ('fiscal_configuracao', []),
                           ('fiscal_regras', []), ('fiscal_regra_nova', []), ('fiscal_produtos', []),
                           ('fiscal_participantes', []), ('fiscal_participante_novo', []),
                           ('fiscal_entrada', [self.ana.pk])):
            self.assertEqual(self.client.get(reverse(nome, args=args)).status_code, 200, nome)
        self.assertContains(self.client.get(reverse('fiscal_configuracao')), 'não configurado')
        r = self.client.post(reverse('fiscal_gerar', args=['pedido']), {'pedido': self.pedido.pk, 'regra': self.venda.pk})
        n = Nota.objects.get()
        self.assertRedirects(r, reverse('fiscal_nota', args=[n.pk]))
        self.assertContains(self.client.get(reverse('fiscal_nota', args=[n.pk])), 'Numerar, assinar e validar')
        r = self.client.post(reverse('fiscal_nota', args=[n.pk]), {'acao': 'preparar'}, follow=True)
        self.assertContains(r, 'não configurado')  # sem certificado no servidor de teste
        self.client.post(reverse('fiscal_produtos'), {'produto': self.alface.pk, 'ncm': '07051100', 'unidade': 'KG', 'origem': '0'})
        self.assertEqual(ProdutoFiscal.objects.get(produto=self.alface).ncm, '07051100')
        Nota.objects.filter(status__in=Nota.PENDENTES).delete()  # uma pendente por vez
        self.client.post(reverse('fiscal_gerar', args=['entrada']), {'cooperado': self.ana.pk, 'entrega': [self.entrega.pk],
                                                                    'regra': self.entrada.pk})
        self.assertEqual(Nota.objects.filter(tipo=0).count(), 1)

    def test_xml_para_baixar(self):
        from django.urls import reverse
        n = self.preparar(self.nota())
        r = self.client.get(reverse('fiscal_xml', args=[n.pk]))
        self.assertEqual(r['Content-Type'], 'application/xml; charset=utf-8')
        self.assertIn(f'filename="{n.numero} - Escola Estadual Morungava - ', r['Content-Disposition'])

    def test_contadora_confere_regras_mas_nao_emite(self):
        from django.urls import reverse
        from pedidos.models import MembroEquipe
        contadora = User.objects.create_user('joana', password='x', is_staff=True)
        MembroEquipe.objects.create(user=contadora, perfil='contador')
        self.client.force_login(contadora)
        dados = {c: getattr(self.venda, c) for c in ('nome', 'tipo', 'natureza', 'cfop', 'cfop_interestadual', 'cst_icms',
                                                      'aliquota_icms', 'cbenef', 'cst_pis', 'aliquota_pis', 'cst_cofins',
                                                      'aliquota_cofins', 'pagamento', 'descricao_pagamento', 'informacoes',
                                                      'finalidade', 'destinatario_tipo', 'destinatario_ie', 'observacao_icms',
                                                      'cst_ibscbs', 'classificacao_tributaria', 'reducao_ibscbs',
                                                      'ente_governamental', 'redutor_compra_governamental', 'funrural',
                                                      'modelo_observacoes', 'irpj', 'prazo_pagamento')}
        dados.update(consumidor_final='on', conferida='on', ativa='on', a_prazo='on')
        self.assertRedirects(self.client.post(reverse('fiscal_regra', args=[self.venda.pk]), dados),
                             reverse('fiscal_regra', args=[self.venda.pk]))
        self.venda.refresh_from_db()
        self.assertTrue(self.venda.conferida)
        self.assertEqual(self.client.get(reverse('fiscal_nota_nova')).status_code, 403)
        self.assertEqual(self.client.post(reverse('fiscal_gerar', args=['pedido']), {}).status_code, 403)

    def test_tesoureiro_emite_mas_nao_mexe_nas_regras(self):
        from django.urls import reverse
        from pedidos.models import MembroEquipe
        t = User.objects.create_user('tes', password='x', is_staff=True)
        MembroEquipe.objects.create(user=t, perfil='administrativo')
        self.client.force_login(t)
        self.assertEqual(self.client.get(reverse('fiscal_nota_nova')).status_code, 200)
        self.assertEqual(self.client.get(reverse('fiscal_regra_nova')).status_code, 403)


class AssinaturaTests(Base):
    """Confere a assinatura do zero, a partir do texto que vai para a SEFAZ: digest da infNFe e RSA do SignedInfo."""

    def conferir(self, texto):
        import base64
        import hashlib
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        ds = 'http://www.w3.org/2000/09/xmldsig#'
        raiz = etree.fromstring(texto.encode())
        inf = raiz.find(f'{{{nfe.NS}}}infNFe')
        assinatura = raiz.find(f'{{{ds}}}Signature')
        # Verificador separado do helper de produção: materializar a raiz
        # evita a regressão de namespaces em subárvores da libxml 2.14.6.
        c14n = lambda el: etree.tostring(etree.fromstring(etree.tostring(el, with_tail=False)),
                                        method='c14n', exclusive=False, with_comments=False)
        digest = base64.b64encode(hashlib.sha1(c14n(inf)).digest()).decode()
        if digest != assinatura.findtext(f'.//{{{ds}}}DigestValue'):
            return False
        try:
            self.certificado.cert.public_key().verify(
                base64.b64decode(assinatura.findtext(f'{{{ds}}}SignatureValue')),
                c14n(assinatura.find(f'{{{ds}}}SignedInfo')), padding.PKCS1v15(), hashes.SHA1())
        except Exception:
            return False
        return True

    def test_assinatura_confere_e_adulteracao_e_detectada(self):
        n = self.preparar(self.nota())
        self.assertTrue(self.conferir(n.xml))
        self.assertFalse(self.conferir(n.xml.replace('<vNF>105.00</vNF>', '<vNF>106.00</vNF>')))
        self.assertIn('<Signature xmlns="http://www.w3.org/2000/09/xmldsig#">', n.xml)
        self.assertIn(f'<Reference URI="#NFe{n.chave}">', n.xml)
        self.assertNotIn('ds:', n.xml)


class SenhaEmArquivoTests(TestCase):
    def test_senha_lida_de_arquivo_com_caracteres_especiais(self):
        import os
        from unittest import mock
        senha = 'a"b\'c\\d $e#f=g'
        caminho = certificado_de_teste(senha=senha.encode())
        arquivo = tempfile.NamedTemporaryFile('w', delete=False, suffix='.senha')
        arquivo.write(senha + '\n')
        arquivo.close()
        with mock.patch.dict(os.environ, {'FISCAL_CERTIFICADO': caminho, 'FISCAL_CERTIFICADO_SENHA_ARQUIVO': arquivo.name}):
            self.assertEqual(nfe.carregar_certificado().cnpj, CNPJ)
        with mock.patch.dict(os.environ, {'FISCAL_CERTIFICADO': caminho, 'FISCAL_CERTIFICADO_SENHA_ARQUIVO': '/nao/existe'}):
            with self.assertRaisesMessage(ValidationError, 'arquivo da senha'):
                nfe.carregar_certificado()

    def test_comando_de_conferencia(self):
        import io
        import os
        from unittest import mock
        from django.core.management import call_command
        from assembleias.models import Cooperativa
        Cooperativa.atual()
        saida = io.StringIO()
        with mock.patch.dict(os.environ, {'FISCAL_CERTIFICADO': certificado_de_teste(), 'FISCAL_CERTIFICADO_SENHA': 'teste'}):
            call_command('conferir_certificado', stdout=saida)
        self.assertIn('Certificado em ordem', saida.getvalue())
        self.assertIn(CNPJ, saida.getvalue())
