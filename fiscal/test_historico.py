"""Importação das notas do sistema anterior, regras derivadas, conferência e telas agrupadas."""

import io
import zipfile
from datetime import date
from decimal import Decimal as D

from django.urls import reverse
from lxml import etree

from cooperados.models import Cooperado
from pedidos.models import Produto

from . import conferencia, historico, nfe
from .models import Configuracao, ItemNota, Nota, NotaAnterior, Participante, ProdutoFiscal, ReferenciaProdutor, RegraFiscal
from .test_sefaz import protocolo
from .tests import Base

NS = nfe.NS


class Fabrica(Base):
    """Gera notas "do sistema anterior" com o nosso próprio emissor e as embrulha como nfeProc autorizadas."""

    def anterior(self, regra, participante, numero, quantidade='10'):
        cfg = Configuracao.atual()
        cfg.proximo_numero = numero
        cfg.save()
        n = Nota.objects.create(tipo=regra.tipo, regra=regra, participante=participante, ambiente=2, criado_por=self.admin)
        ItemNota.objects.create(nota=n, produto=self.alface, quantidade=D(quantidade), valor_unitario=D('3'))
        if regra.exige_referencia:
            ReferenciaProdutor.objects.create(nota=n, emissao=date(2026, 3, 1), cpf='52998224725', ie='0123456789',
                                              serie=206, numero=209244)
        self.preparar(n)
        proc = f'<nfeProc xmlns="{NS}" versao="4.00">{n.xml}{protocolo(n.chave)}</nfeProc>'
        n.delete()
        return proc.encode()

    def zip_com(self, arquivos):
        caminho = self.pasta / 'notas.zip'
        with zipfile.ZipFile(caminho, 'w') as z:
            for nome, dados in arquivos.items():
                z.writestr(nome, dados)
        return caminho

    def setUp(self):
        super().setUp()
        import tempfile
        from pathlib import Path
        self.pasta = Path(tempfile.mkdtemp())
        self.cnpj = '18028147000155'
        from assembleias.models import Cooperativa
        c = Cooperativa.atual()
        c.cnpj = self.cnpj
        c.save()
        self.escolar = RegraFiscal.objects.create(
            nome='Venda Destinada a Alimentacao Escolar', tipo=1, natureza='Venda Destinada a Alimentacao Escolar',
            cfop='5102', cst_icms='40', cst_pis='07', cst_cofins='07', pagamento='04',
            observacao_icms='CLXXIV - saidas internas de generos alimenticios regionais a merenda escolar',
            informacoes='Sociedade Cooperativa cfe Lei no 5.764/1971 Art. 3o.')
        self.conab = RegraFiscal.objects.create(
            nome='Aquisicao para CONAB', tipo=0, natureza='Aquisicao para CONAB', cfop='1102', cst_icms='51',
            cst_pis='08', cst_cofins='08', pagamento='17', consumidor_final=False, exige_referencia=True,
            funrural=D('1.50'))
        self.escola.indicador_ie, self.escola.ie = 1, '0151154422'
        self.escola.save()
        self.produtor = Participante.objects.create(
            nome='Ana Produtora', documento='52998224725', indicador_ie=1, ie='0123456789', logradouro='Estrada',
            bairro='Morungava', codigo_municipio='4309209', municipio='Gravataí', cep='94251010')
        arquivos = {f'nf-e_proc{n}.xml': self.anterior(self.escolar, self.escola, n) for n in range(32565500, 32565510)}
        arquivos.update({f'nf-e_proc{n}.xml': self.anterior(self.conab, self.produtor, n) for n in range(32565510, 32565514)})
        arquivos['quebrado.xml'] = b'<nfeProc'
        self.zip = self.zip_com(arquivos)
        # o histórico tem de ser a única fonte: apaga as regras e os cadastros usados para fabricar
        Nota.objects.all().delete()
        RegraFiscal.objects.filter(pk__in=[self.escolar.pk, self.conab.pk]).delete()
        Participante.objects.filter(pk__in=[self.escola.pk, self.produtor.pk]).delete()
        ProdutoFiscal.objects.all().delete()
        cfg = Configuracao.atual()
        cfg.proximo_numero, cfg.ie = 1, ''
        cfg.save()


class ImportacaoTests(Fabrica):
    def test_importa_e_aprende(self):
        resumo = historico.importar([self.zip], self.cnpj)
        self.assertEqual((resumo['notas autorizadas'], resumo['ilegíveis']), (14, 1))
        self.assertEqual(NotaAnterior.objects.count(), 14)
        criadas, _ = historico.criar_regras()
        self.assertEqual(criadas, 2)
        venda = RegraFiscal.objects.get(nome='Venda Destinada a Alimentacao Escolar')
        self.assertEqual((venda.cfop, venda.cst_icms, venda.cst_pis, venda.pagamento, venda.destinatario_ie,
                          venda.destinatario_tipo, venda.conferida), ('5102', '40', '07', '04', '1', 'cnpj', False))
        self.assertIn('CLXXIV', venda.observacao_icms)
        self.assertEqual(venda.historico['notas'], 10)
        entrada = RegraFiscal.objects.get(nome='Aquisicao para CONAB')
        self.assertEqual((entrada.tipo, entrada.cst_icms, entrada.funrural, entrada.exige_referencia,
                          entrada.destinatario_tipo), (0, '51', D('1.50'), True, 'cpf'))
        self.assertEqual(entrada.informacoes, '')  # o texto variável do FUNRURAL não vira texto fixo
        self.assertFalse(RegraFiscal.objects.get(pk=self.venda.pk).ativa)  # as de ponto de partida saem de cena
        novos, total = historico.cadastrar_participantes()
        self.assertEqual(total, 2)
        self.assertEqual(Participante.objects.get(documento='52998224725').ie, '0123456789')
        historico.cadastrar_ncm()
        self.assertEqual(ProdutoFiscal.objects.get(produto=self.alface).ncm, '07051900')
        serie, proximo, ie = historico.acertar_numeracao()
        self.assertEqual((serie, proximo, ie), (1, 32565514, '0960000000'))

    def test_reimportar_nao_duplica_e_regra_conferida_so_atualiza_o_historico(self):
        historico.importar([self.zip], self.cnpj)
        historico.criar_regras()
        regra = RegraFiscal.objects.get(nome='Venda Destinada a Alimentacao Escolar')
        regra.cst_icms, regra.conferida = '41', True
        regra.save()
        historico.importar([self.zip], self.cnpj)
        historico.criar_regras()
        regra.refresh_from_db()
        self.assertEqual((NotaAnterior.objects.count(), regra.cst_icms), (14, '41'))

    def test_numeracao_nunca_volta(self):
        historico.importar([self.zip], self.cnpj)
        cfg = Configuracao.atual()
        cfg.proximo_numero = 40000000
        cfg.save()
        self.assertEqual(historico.acertar_numeracao()[1], 40000000)

    def test_nota_de_outro_emitente_e_cancelada(self):
        from assembleias.models import Cooperativa
        resumo = historico.importar([self.zip], '11222333000181')
        self.assertEqual(resumo['de outro emitente'], 14)
        evento = (f'<procEventoNFe xmlns="{NS}" versao="1.00"><retEvento versao="1.00"><infEvento><tpEvento>110111</tpEvento>'
                  f'<cStat>135</cStat><chNFe>{{}}</chNFe></infEvento></retEvento></procEventoNFe>')
        historico.importar([self.zip], self.cnpj)
        chave = NotaAnterior.objects.first().chave
        (self.pasta / 'ev.xml').write_text(evento.format(chave))
        historico.importar([self.pasta / 'ev.xml'], self.cnpj)
        self.assertTrue(NotaAnterior.objects.get(chave=chave).cancelada)

    def test_comando(self):
        from django.core.management import call_command
        saida = io.StringIO()
        call_command('importar_notas_anteriores', str(self.zip), stdout=saida)
        self.assertIn('regras fiscais: 2 criadas', saida.getvalue())
        self.assertIn('próxima nota 32565514', saida.getvalue())


class ConferenciaTests(Fabrica):
    def setUp(self):
        super().setUp()
        historico.importar([self.zip], self.cnpj)
        historico.criar_regras()
        historico.cadastrar_participantes()
        historico.cadastrar_ncm()
        historico.acertar_numeracao()
        self.regra = RegraFiscal.objects.get(nome='Venda Destinada a Alimentacao Escolar')

    def textos(self, avisos, nivel=None):
        return ' | '.join(a['texto'] for a in avisos if nivel is None or a['nivel'] == nivel)

    def test_regra_igual_ao_historico(self):
        self.assertIn('Igual a 100% das 10 notas', self.textos(conferencia.da_regra(self.regra), 'ok'))

    def test_regra_que_destoa_do_historico(self):
        self.regra.cst_icms = '50'
        self.assertIn('CST do ICMS "50" nunca foi usado', self.textos(conferencia.da_regra(self.regra), 'atencao'))

    def test_coerencia_da_regra(self):
        self.regra.cfop, self.regra.cst_icms, self.regra.observacao_icms = '1102', '00', ''
        textos = self.textos(conferencia.da_regra(self.regra), 'erro')
        self.assertIn('CFOP 1102 é de entrada', textos)
        self.assertIn('sem alíquota', textos)

    def test_alíquotas_da_reforma_desatualizadas(self):
        cfg = Configuracao.atual()
        cfg.reforma_ano = 2025
        cfg.save()
        self.assertIn('atualize para', self.textos(conferencia.da_regra(self.regra), 'erro'))

    def test_nota_com_destinatario_fora_do_esperado(self):
        escola = Participante.objects.get(documento='92941681000100')
        escola.indicador_ie = 9
        escola.save()
        n = Nota.objects.create(tipo=1, regra=self.regra, participante=escola, ambiente=2, criado_por=self.admin)
        ItemNota.objects.create(nota=n, produto=self.alface, quantidade=D('1'), valor_unitario=D('1'))
        self.assertIn('costuma ser: Contribuinte do ICMS', self.textos(conferencia.da_nota(n), 'atencao'))
        self.assertNotIn('HOMOLOGACAO', escola.nome)

    def test_entrada_sem_referencia_e_impostos(self):
        regra = RegraFiscal.objects.get(nome='Aquisicao para CONAB')
        produtor = Participante.objects.get(documento='52998224725')
        n = Nota.objects.create(tipo=0, regra=regra, participante=produtor, ambiente=2, criado_por=self.admin)
        ItemNota.objects.create(nota=n, produto=self.alface, quantidade=D('100'), valor_unitario=D('2'))
        self.assertIn('Falta a nota do produtor', self.textos(conferencia.da_nota(n), 'erro'))
        i = conferencia.impostos(n)
        self.assertEqual((i['total'], i['outras_icms'], i['cbs'][1]), (D('200'), D('200'), D('0.00')))
        ReferenciaProdutor.objects.create(nota=n, emissao=date(2026, 3, 1), cpf='52998224725', ie='0123456789',
                                          serie=206, numero=209244)
        self.preparar(n)
        raiz = etree.fromstring(n.xml.encode())
        self.assertEqual(raiz.findtext(f'.//{{{NS}}}refNFP/{{{NS}}}nNF'), '209244')
        self.assertIn('Recolhido FUNRURAL de 1,50% sobre o valor da NF-e = R$ 3,00.', n.xml)


class GeracaoReformaTests(Fabrica):
    def test_ibscbs_infadfisco_e_compra_governamental_validam_no_esquema(self):
        historico.importar([self.zip], self.cnpj)
        historico.criar_regras()
        historico.cadastrar_participantes()
        historico.cadastrar_ncm()
        historico.acertar_numeracao()
        regra = RegraFiscal.objects.get(nome='Venda Destinada a Alimentacao Escolar')
        regra.ente_governamental = '4'
        regra.save()
        escola = Participante.objects.get(documento='92941681000100')
        n = Nota.objects.create(tipo=1, regra=regra, participante=escola, ambiente=2, criado_por=self.admin)
        ItemNota.objects.create(nota=n, produto=self.alface, quantidade=D('10'), valor_unitario=D('45.5'))
        self.preparar(n)
        raiz = etree.fromstring(n.xml.encode())
        self.assertEqual(nfe.validar(raiz), [])
        t = lambda c: raiz.findtext('.//' + '/'.join(f'{{{NS}}}{p}' for p in c.split('/')))
        self.assertEqual((t('IBSCBS/CST'), t('IBSCBS/cClassTrib'), t('gIBSUF/pIBSUF'), t('gCBS/pCBS'),
                          t('gIBSUF/gRed/pRedAliq'), t('gIBSUF/gRed/pAliqEfet')),
                         ('200', '200020', '0.10', '0.90', '100.00', '0.00'))
        self.assertEqual((t('IBSCBSTot/vBCIBSCBS'), t('total/vNFTot')), ('455.00', '455.00'))
        self.assertEqual((t('gCompraGov/tpEnteGov'), t('gCompraGov/pRedutor')), ('4', '100.00'))
        self.assertIn('CLXXIV', t('infAdic/infAdFisco'))
        self.assertIn('5.764', t('infAdic/infCpl'))
        self.assertEqual((t('pag/detPag/indPag'), t('pag/detPag/tPag')), ('1', '04'))


class TelasTests(Fabrica):
    def setUp(self):
        super().setUp()
        historico.importar([self.zip], self.cnpj)
        historico.criar_regras()
        historico.cadastrar_participantes()
        self.client.force_login(self.admin)

    def test_regra_agrupada_com_conferencia_e_historico(self):
        regra = RegraFiscal.objects.get(nome='Venda Destinada a Alimentacao Escolar')
        r = self.client.get(reverse('fiscal_regra', args=[regra.pk]))
        for texto in ('IBS e CBS (reforma tributária)', 'Destinatário esperado', 'Conferência: esta regra pertence',
                      'Como esta operação foi emitida no sistema anterior', 'Igual a 100% das 10 notas'):
            self.assertContains(r, texto)

    def test_nota_em_abas_e_sugestao_de_ncm(self):
        regra = RegraFiscal.objects.get(nome='Aquisicao para CONAB')
        produtor = Participante.objects.get(documento='52998224725')
        n = Nota.objects.create(tipo=0, regra=regra, participante=produtor, ambiente=2, criado_por=self.admin)
        url = reverse('fiscal_nota', args=[n.pk])
        r = self.client.get(url)
        for texto in ('href="#itens"', 'id="impostos"', 'Notas de produtor em talão', 'Falta a nota do produtor'):
            self.assertContains(r, texto)
        self.client.post(url, {'acao': 'nfp', 'aba': 'referencias', 'emissao': '2026-03-01', 'serie': '206',
                               'numero': '209244', 'cpf': '52998224725', 'ie': '0123456789', 'modelo': '04', 'uf': 'RS'})
        self.assertEqual(n.referencias_produtor.count(), 1)
        historico.cadastrar_ncm()
        couve = Produto.objects.create(nome='Alface crespa orgânica')
        r = self.client.get(reverse('fiscal_produtos'))
        self.assertContains(r, 'no sistema anterior')
        self.assertContains(self.client.get(reverse('fiscal_anteriores'), {'natureza': 'Aquisicao para CONAB'}), '32565513')
