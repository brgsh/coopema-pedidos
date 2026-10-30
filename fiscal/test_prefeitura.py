"""Nota da prefeitura (empenho, entregas, programa, recibos, IRPJ, produtores e CAF) e o que se aprende das notas."""

from datetime import date, timedelta
from decimal import Decimal as D

from django.urls import reverse
from django.utils import timezone
from lxml import etree

from cooperados.models import Cooperado, Propriedade, UnidadeProdutiva, VinculoUnidade
from fornecimentos import servicos as fornecimentos
from fornecimentos.models import Comprador, Empenho, PrecoProduto, Programa, TabelaPreco

from . import historico, nfe, servicos
from .models import Configuracao, Nota, Participante, ProgramaEntrega, RegraFiscal
from .test_historico import CNPJ, Fabrica
from .tests import Base

TEXTO_FIXO = ('Sociedade Cooperativa cfe Lei no 5.764/1971 Art. 3o. Isencao de CSLL cfe Lei,4 Art. 39. Isencao de IRPJ cfe '
              'Lei no 9.580/2018 Art. 193. Mercadoria oriunda 100% de cooperado destinados ao Programa de Aquisicao de '
              'Alimentos - PAA. Nao incidencia de retencao de PIS/Pasep, COFINS e CSLL, conforme estabelecido no Art. 25 da '
              'IN RFB 1.234, de 11 de janeiro de 2012.')


class LeituraDoTextoTests(Base):
    def test_programas_escritos_de_varios_jeitos(self):
        for escrito, nome in (('EMEFs', 'EMEF'), ('EMEIS', 'EMEI'), ('EMEI - Entrega 08/04/2026', 'EMEI'),
                              ('QUILOMBILAS', 'QUILOMBOLAS'), ('Filantropicas I e II - Entrega: 08/06/2026', 'FILANTROPICAS'),
                              ('EJA', 'EJA')):
            self.assertEqual(historico.programa(escrito), nome)

    def test_partes_variaveis_e_parte_fixa(self):
        texto = (TEXTO_FIXO + ' DEPOSITO EM FAVOR DESTE EMITENTE:   BANCO  CRESSOL  No 133  -  AG 5751,  CONTA  75467-6.   '
                 'AQUISICAO DE ALIMENTO ESCOLAR PARA ESCOLAS MUNICIPAIS CONFORME EMPENHO No 27028/2026.   Entrega  em:  '
                 '19/10/2026.   Programa: EMEFs. Recolhido IRPJ de 1,20% sobre o valor da NF-e = R$ 167,47. RECIBOS: 6402; 6403')
        v = historico._variaveis(texto)
        self.assertEqual((v['banco'], v['empenho'], v['entrega'], v['programa'], v['irpj'], v['recibos']),
                         ('BANCO CRESSOL No 133 - AG 5751, CONTA 75467-6', '27028/2026', date(2026, 10, 19), 'EMEF', '1.20',
                          '6402; 6403'))
        self.assertEqual(historico._fixo(texto), TEXTO_FIXO)


class NotaDaPrefeituraTests(Base):
    def setUp(self):
        super().setUp()
        hoje = timezone.localdate()
        self.hoje = hoje
        cfg = Configuracao.atual()
        cfg.dados_bancarios = 'BANCO CRESSOL No 133 - AG 5751, CONTA 75467-6'
        cfg.save()
        smed = Programa.objects.get(sigla='PNAE Municipal')
        self.comprador = Comprador.objects.create(nome='SMED Gravataí', programa=smed, documento='87.890.992/0001-58')
        Participante.objects.create(nome='MUNICIPIO DE GRAVATAI', documento='87890992000158', indicador_ie=2,
                                    logradouro='AV ITACOLOMI', numero='3600', bairro='SAO VICENTE', codigo_municipio='4309209',
                                    municipio='GRAVATAI', cep='92155052', comprador=self.comprador)
        self.empenho = Empenho.objects.create(comprador=self.comprador, numero='27028/2026', inicio=hoje - timedelta(days=10),
                                              fim=hoje + timedelta(days=10), criado_por=self.admin)
        self.regra = RegraFiscal.objects.create(
            nome='Venda Destinada a Alimentacao Escolar PNAE', tipo=1, natureza='Venda Destinada a Alimentacao Escolar PNAE',
            cfop='5102', cst_icms='40', cst_pis='07', cst_cofins='07', pagamento='16', a_prazo=True,
            destinatario_tipo='cnpj', destinatario_ie='2', informacoes=TEXTO_FIXO,
            modelo_observacoes=historico.MODELO_PREFEITURA, irpj=D('1.20'), listar_recibos=True, listar_produtores=True)
        self.emef = ProgramaEntrega.objects.create(nome='EMEF')
        tabela = TabelaPreco.objects.create(nome='Geral', inicio=hoje - timedelta(days=30), fim=hoje + timedelta(days=30), taxa=D('10'))
        PrecoProduto.objects.create(tabela=tabela, produto=self.alface, preco=D('3.66'))
        self.entregas = []
        for nome, cpf, caf, qtd in (('Ana Produtora', '52998224725', 'RS-CAF-1', '400'), ('Beto Produtor', '11144477735', '', '514')):
            c = Cooperado.objects.create(nome=nome, cpf=cpf)
            unidade = UnidadeProdutiva.objects.create(nome=f'Fam {nome}', caf_numero=caf)
            VinculoUnidade.objects.create(cooperado=c, unidade=unidade)
            Propriedade.objects.create(unidade=unidade, nome='Sítio')
            f, _ = fornecimentos.atribuir(cooperado=c, produto=self.alface, programa=smed, data_entrega=hoje,
                                          quantidade=D(qtd), usuario=self.admin)
            fornecimentos.responder(f, 'confirmar')
            fornecimentos.registrar_entrega(f, f.quantidade_confirmada)
            self.entregas.append(f)

    def nota(self):
        entregas = servicos.entregas_do_empenho(self.empenho, self.hoje - timedelta(days=1), self.hoje)
        return servicos.nota_do_empenho(self.empenho, self.regra, self.admin, entregas, entrega_em=date(2026, 10, 19),
                                        programa=self.emef, recibos='6402 6403, 6404;6405')

    def test_soma_as_entregas_e_liga_os_produtores(self):
        n = self.nota()
        item = n.itens.get()
        self.assertEqual((item.quantidade, item.valor_unitario, n.empenho_numero), (D('914'), D('3.66'), '27028/2026'))
        self.assertEqual(n.fornecimentos.count(), 2)
        self.assertEqual(list(servicos.entregas_do_empenho(self.empenho, self.hoje, self.hoje)), [])  # já têm nota

    def test_observacoes_na_ordem_e_produtores_com_caf(self):
        n = self.nota()
        texto = nfe.informacoes_complementares(n)
        esperado = (TEXTO_FIXO + ' DEPOSITO EM FAVOR DESTE EMITENTE: BANCO CRESSOL No 133 - AG 5751, CONTA 75467-6. '
                    'AQUISICAO DE ALIMENTO ESCOLAR PARA ESCOLAS MUNICIPAIS CONFORME EMPENHO No 27028/2026. Entrega em: '
                    '19/10/2026. Programa: EMEF. Recolhido IRPJ de 1,20% sobre o valor da NF-e = R$ 40,14. '
                    'RECIBOS: 6402; 6403; 6404; 6405; PRODUTORES: Ana Produtora (CAF RS-CAF-1); '
                    'Beto Produtor (CAF não informada).')
        self.assertEqual(texto, esperado)

    def test_xml_com_fatura_e_texto_valida_no_esquema(self):
        n = self.preparar(self.nota())
        raiz = etree.fromstring(n.xml.encode())
        self.assertEqual(nfe.validar(raiz), [])
        t = lambda c: raiz.findtext('.//' + '/'.join(f'{{{nfe.NS}}}{p}' for p in c.split('/')))
        self.assertEqual((t('cobr/fat/nFat'), t('cobr/fat/vLiq'), t('cobr/dup/nDup'), t('cobr/dup/vDup')),
                         (str(n.numero), '3345.24', '001', '3345.24'))
        self.assertIn('PRODUTORES: Ana Produtora (CAF RS-CAF-1)', t('infAdic/infCpl'))
        self.assertEqual(t('emit/xFant'), 'COOPEMA')

    def test_tela_da_nota_do_empenho(self):
        self.client.force_login(self.admin)
        url = reverse('fiscal_nota_empenho')
        r = self.client.get(url, {'empenho': self.empenho.pk})
        self.assertContains(r, 'Ana Produtora')
        self.assertContains(r, 'RS-CAF-1')
        r = self.client.post(url, {'empenho': self.empenho.pk, 'de': self.empenho.inicio.isoformat(),
                                   'ate': self.empenho.fim.isoformat(), 'regra': self.regra.pk, 'programa': self.emef.pk,
                                   'entrega_em': '2026-10-19', 'recibos': '6402; 6403',
                                   'entrega': [f.pk for f in self.entregas]})
        nota = Nota.objects.get()
        self.assertRedirects(r, reverse('fiscal_nota', args=[nota.pk]) + '#observacoes', fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse('fiscal_nota', args=[nota.pk])), 'RECIBOS: 6402; 6403;')


class CadastrosDasNotasTests(Fabrica):
    def test_cria_cooperados_compradores_e_emitente(self):
        historico.importar_tudo([self.zip], CNPJ)
        ana = Cooperado.objects.get(cpf='52998224725')
        self.assertEqual(ana.fiscal.documento, '52998224725')
        self.assertIn('Falta a CAF', ana.observacoes)
        comprador = Comprador.objects.get(documento='92.941.681/0001-00')
        self.assertEqual((comprador.fiscal.documento, comprador.programa.sigla), ('92941681000100', 'PNAE Estadual'))
        cfg = Configuracao.atual()
        self.assertEqual((cfg.logradouro, cfg.cep), ('Rodovia Teixeirinha', '94251010'))  # o das notas fabricadas
        historico.importar_tudo([self.zip], CNPJ)  # de novo: não duplica
        self.assertEqual((Cooperado.objects.filter(cpf='52998224725').count(),
                          Comprador.objects.filter(documento='92.941.681/0001-00').count()), (1, 1))
