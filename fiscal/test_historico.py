"""Notas importadas como notas do sistema, operações derivadas, pendência única, exclusão, devolução, financeiro e telas."""

import io
import tempfile
import zipfile
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from django.core.exceptions import ValidationError
from django.urls import reverse
from lxml import etree

from financeiro.models import Categoria, Movimento
from pedidos.models import Produto

from . import conferencia, historico, leitura, nfe, sefaz, servicos
from .models import Configuracao, ItemNota, Nota, NotaAnterior, Participante, ProdutoFiscal, ReferenciaProdutor, RegraFiscal
from .test_sefaz import Falsa, protocolo, ret_envio, ret_evento
from .tests import Base

NS = nfe.NS
CNPJ = '18028147000155'


class Fabrica(Base):
    """Gera notas "de outro sistema" com o nosso emissor, embrulhadas como nfeProc autorizadas, num zip."""

    def anterior(self, regra, participante, numero):
        cfg = Configuracao.atual()
        cfg.proximo_numero = numero
        cfg.save()
        n = Nota.objects.create(tipo=regra.tipo, regra=regra, participante=participante, ambiente=2, criado_por=self.admin)
        ItemNota.objects.create(nota=n, produto=self.alface, quantidade=D('10'), valor_unitario=D('3'))
        if regra.exige_referencia:
            ReferenciaProdutor.objects.create(nota=n, emissao=date(2026, 3, 1), cpf='52998224725', ie='0123456789',
                                              serie=206, numero=209244)
        self.preparar(n)
        proc = f'<nfeProc xmlns="{NS}" versao="4.00">{n.xml}{protocolo(n.chave)}</nfeProc>'
        n.delete()
        return proc.encode()

    def setUp(self):
        super().setUp()
        self.pasta = Path(tempfile.mkdtemp())
        from assembleias.models import Cooperativa
        c = Cooperativa.atual()
        c.cnpj = CNPJ
        c.save()
        escolar = RegraFiscal.objects.create(
            nome='Venda Destinada a Alimentacao Escolar', tipo=1, natureza='Venda Destinada a Alimentacao Escolar',
            cfop='5102', cst_icms='40', cst_pis='07', cst_cofins='07', pagamento='04',
            observacao_icms='CLXXIV - saidas internas de generos alimenticios regionais a merenda escolar',
            informacoes='Sociedade Cooperativa cfe Lei no 5.764/1971 Art. 3o.')
        conab = RegraFiscal.objects.create(
            nome='Aquisicao para CONAB', tipo=0, natureza='Aquisicao para CONAB', cfop='1102', cst_icms='51',
            cst_pis='08', cst_cofins='08', pagamento='17', consumidor_final=False, exige_referencia=True, funrural=D('1.50'))
        devolucao = RegraFiscal.objects.create(
            nome='Devolucao de Vendas (Alimentacao Escolar)', tipo=0, finalidade=4,
            natureza='Devolucao de Vendas (Alimentacao Escolar)', cfop='1202', cst_icms='40', cst_pis='08',
            cst_cofins='08', pagamento='90', consumidor_final=False)
        self.escola.indicador_ie, self.escola.ie = 1, '0151154422'
        self.escola.save()
        produtor = Participante.objects.create(
            nome='Ana Produtora', documento='52998224725', indicador_ie=1, ie='0123456789', logradouro='Estrada',
            bairro='Morungava', codigo_municipio='4309209', municipio='Gravataí', cep='94251010')
        arquivos = {f'v{n}.xml': self.anterior(escolar, self.escola, n) for n in range(32565500, 32565510)}
        arquivos.update({f'c{n}.xml': self.anterior(conab, produtor, n) for n in range(32565510, 32565514)})
        arquivos['d.xml'] = self.anterior(devolucao, self.escola, 32565514)
        arquivos['quebrado.xml'] = b'<nfeProc'
        self.zip = self.pasta / 'notas.zip'
        with zipfile.ZipFile(self.zip, 'w') as z:
            for nome, dados in arquivos.items():
                z.writestr(nome, dados)
        # o arquivo tem de ser a única fonte: some tudo o que foi usado para fabricar
        Nota.objects.all().delete()
        RegraFiscal.objects.filter(pk__in=[escolar.pk, conab.pk, devolucao.pk]).delete()
        Participante.objects.filter(pk__in=[self.escola.pk, produtor.pk]).delete()
        ProdutoFiscal.objects.all().delete()
        cfg = Configuracao.atual()
        cfg.proximo_numero, cfg.ie, cfg.ambiente = 1, '', 2  # as notas fabricadas são de homologação
        cfg.save()

    def importar(self):
        resumo = historico.importar_tudo([self.zip], CNPJ)
        cfg = Configuracao.atual()
        cfg.ambiente = 2
        cfg.save()
        return resumo


class ImportacaoTests(Fabrica):
    def test_xml_vira_nota_do_sistema(self):
        resumo = self.importar()
        self.assertEqual((resumo['notas novas'], resumo['ilegíveis'], resumo['regras criadas']), (15, 1, 3))
        n = Nota.objects.get(numero=32565500)
        self.assertEqual((n.status, n.importada, n.tipo, n.regra.nome), (Nota.AUTORIZADA, True, 1,
                                                                         'Venda Destinada a Alimentacao Escolar'))
        self.assertEqual((n.itens.get().ncm, n.itens.get().produto, n.valor_total), ('07051900', self.alface, D('30.00')))
        self.assertTrue(n.xml_autorizado and n.protocolo)
        self.assertIsNone(n.movimento)  # nota importada não vai para o financeiro
        entrada = Nota.objects.get(numero=32565510)
        self.assertEqual(entrada.referencias_produtor.get().numero, 209244)
        self.assertEqual((resumo['próxima nota'], resumo['IE gravada']), (32565515, '0960000000'))
        venda = RegraFiscal.objects.get(nome='Venda Destinada a Alimentacao Escolar')
        self.assertEqual((venda.cst_icms, venda.destinatario_ie, venda.categoria_financeira.chave, venda.conferida),
                         ('40', '1', 'vendas_pnae_estadual', False))
        self.assertEqual(RegraFiscal.objects.get(finalidade=4).categoria_financeira.chave, 'devolucoes_vendas')
        self.assertIsNone(RegraFiscal.objects.get(nome='Aquisicao para CONAB').categoria_financeira)
        self.assertEqual(ProdutoFiscal.objects.get(produto=self.alface).ncm, '07051900')

    def test_reimportar_nao_duplica_e_absorve_importacao_antiga(self):
        self.importar()
        n = Nota.objects.get(numero=32565500)
        NotaAnterior.objects.create(chave='x' * 44, serie=1, numero=1, emissao=n.emissao, tipo=1, natureza='x', cfop='5102',
                                    nome='x', documento='1', valor=1, protocolo='1', xml=n.xml_autorizado)
        historico.importar_tudo([self.zip], CNPJ)
        self.assertEqual((Nota.objects.count(), NotaAnterior.objects.count()), (15, 0))

    def test_cancelamento_no_arquivo(self):
        self.importar()
        chave = Nota.objects.get(numero=32565501).chave
        (self.pasta / 'ev.xml').write_text(
            f'<procEventoNFe xmlns="{NS}" versao="1.00"><retEvento versao="1.00"><infEvento><tpEvento>110111</tpEvento>'
            f'<cStat>135</cStat><chNFe>{chave}</chNFe></infEvento></retEvento></procEventoNFe>')
        historico.importar_tudo([self.zip, self.pasta / 'ev.xml'], CNPJ)
        self.assertEqual(Nota.objects.get(chave=chave).status, Nota.CANCELADA)

    def test_comando(self):
        from django.core.management import call_command
        saida = io.StringIO()
        call_command('importar_notas_anteriores', str(self.zip), stdout=saida)
        self.assertIn('notas novas: 15', saida.getvalue())


class FluxoTests(Fabrica):
    def setUp(self):
        super().setUp()
        self.importar()
        self.venda = RegraFiscal.objects.get(nome='Venda Destinada a Alimentacao Escolar')
        self.escola = Participante.objects.get(documento='92941681000100')

    def nova(self):
        n = servicos.nova(regra=self.venda, participante=self.escola, usuario=self.admin)
        ItemNota.objects.create(nota=n, produto=self.alface, quantidade=D('10'), valor_unitario=D('45.5'))
        return n

    def test_so_uma_nota_pendente_por_vez(self):
        n = self.nova()
        with self.assertRaisesMessage(ValidationError, 'nota pendente'):
            self.nova()
        self.preparar(n)
        with self.assertRaisesMessage(ValidationError, 'nota pendente'):
            self.nova()
        sefaz.transmitir(n, self.admin, Falsa(ret_envio(n.chave)))
        self.nova()

    def test_excluir_devolve_o_ultimo_numero(self):
        n = self.preparar(self.nova())
        numero = n.numero
        self.assertEqual(servicos.excluir(n), '')
        self.assertEqual(Configuracao.atual().proximo_numero, numero)
        m = self.preparar(self.nova())
        m.transmitida_em = m.emissao
        m.save()
        with self.assertRaisesMessage(ValidationError, 'já foi à SEFAZ'):
            servicos.excluir(m)

    def test_excluir_numero_do_meio_avisa_para_inutilizar(self):
        n = self.preparar(self.nova())
        cfg = Configuracao.atual()
        cfg.proximo_numero += 5
        cfg.save()
        self.assertIn('inutilize', servicos.excluir(n))

    def test_autorizada_lanca_no_financeiro_e_cancelamento_cancela(self):
        n = self.preparar(self.nova())
        sefaz.transmitir(n, self.admin, Falsa(ret_envio(n.chave)))
        m = n.movimento
        self.assertEqual((m.tipo, m.valor, m.categoria.chave, m.pago(), m.documento),
                         ('receita', D('455.00'), 'vendas_pnae_estadual', False, f'NF-e {n.numero}'))
        sefaz.cancelar(n, 'Pedido cancelado pelo comprador', self.admin, certificado=self.certificado,
                       conexao=Falsa(ret_evento(n.chave)))
        m.refresh_from_db()
        self.assertTrue(m.cancelado)

    def test_devolucao_de_venda(self):
        original = Nota.objects.get(numero=32565500)
        d = servicos.devolucao(original, self.admin)
        self.assertEqual((d.tipo, d.regra.finalidade, d.participante, d.referencias), (0, 4, original.participante,
                                                                                     original.chave))
        self.assertEqual(d.itens.get().ncm, '07051900')
        self.preparar(d)
        raiz = etree.fromstring(d.xml.encode())
        self.assertEqual((raiz.findtext(f'.//{{{NS}}}finNFe'), raiz.findtext(f'.//{{{NS}}}refNFe')), ('4', original.chave))
        sefaz.transmitir(d, self.admin, Falsa(ret_envio(d.chave)))
        self.assertEqual((d.movimento.tipo, d.movimento.categoria.chave), ('despesa', 'devolucoes_vendas'))

    def test_nome_do_arquivo(self):
        n = Nota.objects.get(numero=32565500)
        n.participante.nome = 'C.E. Rodrigues Alves / Cachoeirinha'
        self.assertRegex(leitura.nome_do_arquivo(n, 'pdf'),
                         r'^32565500 - C\.E\. Rodrigues Alves Cachoeirinha - \d{2}-\d{2}-\d{4}\.pdf$')


class TelasTests(Fabrica):
    def setUp(self):
        super().setUp()
        self.importar()
        self.client.force_login(self.admin)

    def test_consulta_com_filtros(self):
        escola = Participante.objects.get(documento='92941681000100')
        r = self.client.get(reverse('fiscal_notas'), {'participante': escola.pk, 'tipo': '1'})
        self.assertContains(r, '10 notas')
        r = self.client.get(reverse('fiscal_notas'), {'q': '32565510'})
        self.assertContains(r, '1 nota ')
        self.assertContains(self.client.get(reverse('fiscal_notas'), {'tipo': '0'}), '5 notas')

    def test_nota_importada_setas_impressao_e_devolucao(self):
        n = Nota.objects.get(numero=32565505)
        r = self.client.get(reverse('fiscal_nota', args=[n.pk]))
        anterior, proxima = Nota.objects.get(numero=32565504), Nota.objects.get(numero=32565506)
        self.assertContains(r, reverse('fiscal_nota', args=[anterior.pk]))
        self.assertContains(r, reverse('fiscal_nota', args=[proxima.pk]))
        self.assertContains(r, 'Imprimir')
        self.assertContains(r, 'Gerar devolução')
        self.assertContains(r, 'CLXXIV')  # observação lida da própria nota
        self.assertNotContains(r, 'Excluir')
        pdf = self.client.get(reverse('fiscal_danfe', args=[n.pk]), {'salvar': '1'})
        self.assertEqual(pdf['Content-Type'], 'application/pdf')
        self.assertIn('attachment', pdf['Content-Disposition'])
        self.assertIn('32565505%20-%20', pdf['Content-Disposition'])
        r = self.client.post(reverse('fiscal_nota', args=[n.pk]), {'acao': 'devolucao'})
        devolvida = Nota.objects.get(status=Nota.RASCUNHO)
        self.assertRedirects(r, reverse('fiscal_nota', args=[devolvida.pk]) + '#itens', fetch_redirect_response=False)

    def test_nova_nota_por_tipo_e_bloqueio(self):
        r = self.client.get(reverse('fiscal_nota_nova'), {'tipo': '0'})
        self.assertContains(r, 'Aquisicao para CONAB')
        self.assertNotContains(r, '>Venda Destinada a Alimentacao Escolar<')
        venda = RegraFiscal.objects.get(nome='Venda Destinada a Alimentacao Escolar')
        produtor = Participante.objects.get(documento='52998224725')
        r = self.client.post(reverse('fiscal_nota_nova'), {'tipo': '1', 'regra': venda.pk, 'participante': produtor.pk})
        self.assertContains(r, 'escolha uma escola ou entidade')
        escola = Participante.objects.get(documento='92941681000100')
        r = self.client.post(reverse('fiscal_nota_nova'), {'tipo': '1', 'regra': venda.pk, 'participante': escola.pk})
        nota = Nota.objects.get(status=Nota.RASCUNHO)
        self.assertRedirects(r, reverse('fiscal_nota', args=[nota.pk]) + '#itens', fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse('fiscal_nota_nova'), {'tipo': '1'}), 'Já existe uma nota pendente')
        self.client.post(reverse('fiscal_nota', args=[nota.pk]), {'acao': 'excluir'})
        self.assertFalse(Nota.objects.filter(pk=nota.pk).exists())

    def test_cadastros_agrupados_e_regra_sem_conferencia_na_tela(self):
        self.assertContains(self.client.get(reverse('fiscal_cadastros')), 'Dados fiscais de compradores e cooperados')
        regra = RegraFiscal.objects.get(nome='Venda Destinada a Alimentacao Escolar')
        r = self.client.get(reverse('fiscal_regra', args=[regra.pk]))
        self.assertContains(r, 'Financeiro')
        self.assertNotContains(r, 'Conferência: esta regra pertence')
        self.assertNotContains(r, 'Como esta operação foi emitida')
