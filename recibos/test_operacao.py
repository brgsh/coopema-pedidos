"""Operação assistida: arredondamento só em UN, sugestões seguras, grupos e programas fiscais, unidades, preços por
modalidade, trilha da semana e permissões (ler não aprova nada)."""

from datetime import date, datetime
from decimal import Decimal as D

from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse

from fiscal.models import ProgramaEntrega
from pedidos.models import Produto

from . import alteracoes as alt
from . import importacao as imp
from . import relatorio, servicos
from . import smed_servicos as ss
from .models import AlteracaoItem, DecisaoColuna, Escola, Importacao, ItemEntrega, Modalidade, PrecoRede, Recibo, VinculoModalidade
from .test_smed import OUTUBRO, planilha_smed
from .tests import MIDIA, SEMANA, Base


@override_settings(MEDIA_ROOT=MIDIA)
class ArredondamentoTests(Base):
    def setUp(self):
        super().setUp()
        Modalidade.objects.filter(pk=self.m['emef'].pk).update(rotulos_planilha=['EMEFS'])

    def lote(self, unidade, produto='ALFACE'):
        terco = 35 + 5 / 9
        conteudo = planilha_smed(grupo='EMEFS', produto=produto, unidade=unidade, colunas=('1 X',),
                                 escolas=[('EMEF Alfa', [terco]), ('EMEF Gama', [8 + 8 / 9])],
                                 cronograma=[(datetime(2026, 10, 26), f'ENTREGA DE 45 {unidade}')])
        lote, _ = ss.receber_lote(self.rede, OUTUBRO, [(f'EMEFS {produto}.xlsx', conteudo)], self.adm)
        return lote.arquivos.get()

    def test_simulacao_lado_a_lado_sem_redistribuir(self):
        i = self.lote('UNIDADE')
        s = ss.simular_arredondamento(i, SEMANA, '1')
        self.assertEqual([(l['escola'], l['arredondado']) for l in s['linhas']], [('EMEF Alfa', D('36')), ('EMEF Gama', D('9'))])
        self.assertEqual((s['total_arredondado'], s['total_anunciado'], s['diferenca_arredondado']), (D('45'), D('45'), D('0')))
        self.assertAlmostEqual(float(s['total_bruto']), 44.444, places=3)
        self.assertTrue(s['pode_arredondar'])
        self.assertFalse(DecisaoColuna.objects.exists(), 'simular não decide nada')

    def test_meio_vai_para_cima(self):
        conteudo = planilha_smed(grupo='EMEFS', produto='ALFACE', unidade='UNIDADE', colunas=('1 X',),
                                 escolas=[('EMEF Alfa', [2.5]), ('EMEF Gama', [3.5])],
                                 cronograma=[(datetime(2026, 10, 26), 'ENTREGA DE 6 UNIDADES')])
        lote, _ = ss.receber_lote(self.rede, OUTUBRO, [('a.xlsx', conteudo)], self.adm)
        s = ss.simular_arredondamento(lote.arquivos.get(), SEMANA, '1')
        self.assertEqual([l['arredondado'] for l in s['linhas']], [D('3'), D('4')])
        self.assertEqual(s['diferenca_arredondado'], D('1'), 'a diferença aparece; não é distribuída')

    def test_arredondar_so_em_unidades(self):
        for unidade in ('KG', 'MOLHOS'):
            i = self.lote(unidade, produto=f'P{unidade}')
            self.assertFalse(ss.simular_arredondamento(i, SEMANA, '1')['pode_arredondar'])
            with self.assertRaisesMessage(ValidationError, 'só vale para produto contado em unidades'):
                ss.decidir_coluna(i, SEMANA, '1', DecisaoColuna.INTEIRO, 'arredondar o quilo', self.adm)
        i = self.lote('UNIDADE')
        d = ss.decidir_coluna(i, SEMANA, '1', DecisaoColuna.INTEIRO, 'proposta aprovada pela direção em 01/11', self.adm)
        self.assertEqual((d.decidido_por, d.importacao.sha256), (self.adm, i.sha256))


@override_settings(MEDIA_ROOT=MIDIA)
class SugestoesTests(Base):
    def setUp(self):
        super().setUp()
        self.filii = self.m['filantropica-ii']
        self.recanto = Escola.objects.create(rede=self.rede, nome='CEI Recanto Encantado', endereco='Rua R')
        self.rocacionista = Escola.objects.create(rede=self.rede, nome='CEI Rocacionista - Padre Aníbal', endereco='Rua P')
        VinculoModalidade.objects.create(escola=self.rocacionista, modalidade=self.filii, ordem=10)
        VinculoModalidade.objects.create(escola=self.recanto, modalidade=self.m['filantropica-i'], ordem=11)

    def test_caso_cei_santo_anibal(self):
        sugestoes, risco = imp.detalhar_sugestoes(self.rede, 'CEI Santo Aníbal', self.filii)
        self.assertEqual(sugestoes[0]['escola'], self.rocacionista)
        self.assertTrue(sugestoes[0]['da_modalidade'])
        self.assertEqual(imp.detalhar_sugestoes(self.rede, 'CEI Santo Aníbal')[0][0]['escola'], self.rocacionista,
                         'a palavra distintiva (Aníbal) decide mesmo sem a modalidade')
        self.assertIsNone(imp.achar_escola(self.rede, 'CEI Santo Aníbal'), 'sugestão não liga nada')

    def test_risco_de_homonimo(self):
        Escola.objects.create(rede=self.rede, nome='EMEF São José', endereco='A')
        Escola.objects.create(rede=self.rede, nome='EMEF São José II', endereco='B')
        sugestoes, risco = imp.detalhar_sugestoes(self.rede, 'E.M.E.F. São José')
        self.assertTrue(risco)
        self.assertEqual({s['escola'].nome for s in sugestoes[:2]}, {'EMEF São José', 'EMEF São José II'})

    def test_confirmar_preserva_as_duas_modalidades(self):
        imp.confirmar_nome(self.rede, 'E.M.E.F. Alfa', self.alfa, self.adm)
        self.assertEqual(set(self.alfa.vinculos.values_list('modalidade__codigo', flat=True)), {'emef', 'eja'})
        with self.assertRaisesMessage(ValidationError, 'já corresponde a outra escola'):
            imp.confirmar_nome(self.rede, 'E.M.E.F. Alfa', self.gama, self.adm)


@override_settings(MEDIA_ROOT=MIDIA)
class MapeamentosTests(Base):
    def test_sugestao_e_confirmacao_de_grupo(self):
        self.assertEqual(ss.sugerir_modalidade(self.rede, 'EMEFS')[0], self.m['emef'])
        m, nota = ss.sugerir_modalidade(self.rede, 'ABEMGRA')
        self.assertEqual(m, self.m['filantropica-i'])
        self.assertIn('confira o contrato', nota)
        self.assertEqual(imp.achar_modalidade(self.rede, 'ABEMGRA'), [], 'sugerir não grava')
        with self.assertRaisesMessage(ValidationError, 'Explique'):
            ss.confirmar_rotulo(self.m['filantropica-i'], 'ABEMGRA', self.direcao, 'ok')
        ss.confirmar_rotulo(self.m['filantropica-i'], 'ABEMGRA', self.direcao, 'contrato 7/2026 cláusula 2')
        self.assertEqual(imp.achar_modalidade(self.rede, 'ABEMGRA'), [self.m['filantropica-i']])
        h = Modalidade.objects.get(pk=self.m['filantropica-i'].pk).history.first()
        self.assertEqual(h.history_user, self.direcao)
        with self.assertRaisesMessage(ValidationError, 'já corresponde'):
            ss.confirmar_rotulo(self.m['filantropica-ii'], 'ABEMGRA', self.direcao, 'tentativa de duplicar')

    def test_programa_da_nfe_nao_depende_da_rota(self):
        programa = ProgramaEntrega.objects.create(nome='PNAE Municipal EMEF')
        ss.definir_programa_nfe(self.m['emef'], programa, self.direcao, 'conforme empenho 27028/2026')
        e1 = self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.entrega(self.gama, self.m['emef'], {self.alface: '5'})
        servicos.trocar_rota(e1, self.r2, 'rota 1 sem caminhão hoje', self.adm)
        c = servicos.consolidacoes(servicos.recibos_esperados(self.rede, SEMANA)['itens'])
        self.assertEqual(c['por_programa_nfe'], {'PNAE Municipal EMEF': D('36.60')})
        self.assertEqual(c['por_rota'], {2: D('36.60')})


@override_settings(MEDIA_ROOT=MIDIA)
class UnidadePrecoTests(Base):
    def test_equivalencia_explicita_por_preco_e_nunca_kg(self):
        espinafre = Produto.objects.create(nome='ESPINAFRE', unidade='maço')
        preco = PrecoRede.objects.create(rede=self.rede, produto=espinafre, unidade='UN', preco=D('4.04'), inicio=date(2026, 1, 1))
        with self.assertRaisesMessage(ValidationError, 'Quilo não é convertido'):
            ss.aceitar_unidade(preco, 'KG', self.direcao, 'tentativa de converter quilo')
        with self.assertRaisesMessage(ValidationError, 'não aprovada'):   # alface não está na decisão de 01/11/2026
            ss.aceitar_unidade(PrecoRede.objects.get(produto=self.alface), 'MOLHOS', self.direcao, 'fora do escopo aprovado')
        ss.aceitar_unidade(preco, 'MOLHOS', self.direcao, 'NF-e da SMED faturam em UN (ex.: 32565533)')
        preco.refresh_from_db()
        self.assertEqual(preco.unidades_aceitas, ['MOLHO'])
        self.assertEqual(preco.history.first().history_user, self.direcao)
        beterraba = PrecoRede.objects.get(produto=self.beterraba)
        self.assertEqual(beterraba.unidades_aceitas, [], 'só o preço escolhido muda')

    def test_preco_de_outra_modalidade_nao_substitui(self):
        tempero = Produto.objects.create(nome='TEMPERO VERDE', unidade='maço')
        ss.cadastrar_preco(self.rede, tempero, self.m['emef'], 'UN', '3,72', date(2026, 1, 1), self.direcao, 'chamada pública EMEF')
        self.entrega(self.alfa, self.m['eja'], {tempero: '6'})
        self.publicar()
        _, pulados = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertIn('sem preço contratado', pulados[0][1])
        [falta], _ = relatorio.faltas(self.rede, SEMANA)
        self.assertEqual((falta['produto'], falta['modalidade']), (tempero, self.m['eja']))
        ss.cadastrar_preco(self.rede, tempero, self.m['eja'], 'UN', '3,72', date(2026, 1, 1), self.direcao, 'contrato EJA 2026')
        [r], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual(r.dados['itens'][-1]['preco'], '3.72')

    def test_preco_da_modalidade_tem_prioridade_sobre_o_geral(self):
        ss.cadastrar_preco(self.rede, self.alface, self.m['eja'], 'UN', '4,00', date(2026, 6, 1), self.direcao, 'aditivo EJA')
        self.assertEqual(servicos.preco_vigente(self.rede, self.alface, SEMANA, self.m['eja']).preco, D('4.00'))
        self.assertEqual(servicos.preco_vigente(self.rede, self.alface, SEMANA, self.m['emef']).preco, D('3.66'))
        with self.assertRaisesMessage(ValidationError, 'Preço inválido'):
            ss.cadastrar_preco(self.rede, self.alface, None, 'UN', '0', date(2026, 1, 1), self.direcao, 'zero não vale')


@override_settings(MEDIA_ROOT=MIDIA)
class TrilhaTests(Base):
    def test_trilha_do_bruto_ao_recibo(self):
        Modalidade.objects.filter(pk=self.m['emef'].pk).update(rotulos_planilha=['EMEFS'])
        conteudo = planilha_smed(grupo='EMEFS', produto='ALFACE', unidade='UNIDADE', colunas=('1 X',),
                                 escolas=[('EMEF Alfa', [35 + 5 / 9]), ('EMEF Gama', [8 + 8 / 9])],
                                 cronograma=[(datetime(2026, 10, 26), 'ENTREGA DE 45 UNIDADES')])
        lote, _ = ss.receber_lote(self.rede, OUTUBRO, [('EMEFS ALFACE.xlsx', conteudo)], self.adm)
        ss.decidir_coluna(lote.arquivos.get(), SEMANA, '1', DecisaoColuna.INTEIRO, 'como a COOPEMA fez em 26/10', self.adm)
        ss.aplicar_lote(lote, self.adm)
        a, _ = alt.registrar(self.rede, SEMANA, 'c.doc', b'doc', 'e-mail 21/10', self.adm)
        alt.aplicar(alt.propor(a, self.adm, tipo=AlteracaoItem.CANCELAR_PRODUTO, escola=self.gama, modalidade=self.m['emef'],
                               produto=self.alface, texto='cancelar o alface'), self.adm)
        self.publicar()
        servicos.emitir(self.rede, SEMANA, self.adm)
        linhas = {l['escola']: l for l in relatorio.trilha(self.rede, SEMANA)}
        alfa, gama = linhas['EMEF Alfa'], linhas['EMEF Gama']
        self.assertEqual((alfa['apos_opcao'], alfa['final'], alfa['no_recibo'], alfa['recibo']), (D('36'), D('36'), D('36'), 6505))
        self.assertTrue(alfa['smed_bruto'].startswith('35.555'))
        self.assertIn('inteiro mais próximo', alfa['opcao'])
        self.assertEqual((gama['apos_opcao'], gama['final'], gama['recibo']), (D('9'), D('0'), None))
        self.assertIn('Cancelar um produto', gama['alteracoes'])
        csv = relatorio.trilha_csv(list(linhas.values())).decode('utf-8-sig')
        self.assertIn('SMED bruto', csv.splitlines()[0])


@override_settings(MEDIA_ROOT=MIDIA)
class PermissoesTests(Base):
    def test_ler_nao_aprova_nem_configura(self):
        self.client.force_login(self.tesoureiro)   # tem recibos.ver
        for nome in ('recibos_configuracao', 'recibos_trilha'):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 200, nome)
        antes = Modalidade.objects.get(pk=self.m['emef'].pk).rotulos_planilha
        resposta = self.client.post(reverse('recibos_configuracao'), {'acao': 'rotulo', 'modalidade': self.m['emef'].pk,
                                                                     'grupo': 'EMEFS', 'motivo': 'tentativa sem permissão'})
        self.assertEqual(resposta.status_code, 404)
        self.assertEqual(Modalidade.objects.get(pk=self.m['emef'].pk).rotulos_planilha, antes)
        self.assertEqual(self.client.get(reverse('recibos_lotes')).status_code, 403)
        self.client.force_login(self.adm)      # importa e aprova, mas não decide regra de negócio
        self.assertEqual(self.client.post(reverse('recibos_configuracao'), {'acao': 'unidade', 'motivo': 'x' * 12}).status_code, 404)
        self.client.force_login(self.operador)
        self.assertEqual(self.client.get(reverse('recibos_trilha')).status_code, 403)

    def test_get_da_conferencia_nao_grava(self):
        Modalidade.objects.filter(pk=self.m['emef'].pk).update(rotulos_planilha=['EMEFS'])
        Produto.objects.create(nome='BRÓCOLIS', unidade='kg')
        lote, _ = ss.receber_lote(self.rede, OUTUBRO, [('EMEFS BRÓCOLIS.xlsx', planilha_smed(grupo='EMEFS'))], self.adm)
        self.client.force_login(self.adm)
        for _ in range(2):
            self.assertEqual(self.client.get(reverse('recibos_lote', args=[lote.pk])).status_code, 200)
        lote.refresh_from_db()
        self.assertEqual((lote.status, ItemEntrega.objects.count(), DecisaoColuna.objects.count()), ('pendente', 0, 0))


@override_settings(MEDIA_ROOT=MIDIA)
class PreviaTests(Base):
    def test_previa_marca_item_sem_preco(self):
        from .tests import conteudo_pdf
        tempero = Produto.objects.create(nome='TEMPERO VERDE', unidade='maço')
        self.entrega(self.alfa, self.m['eja'], {tempero: '6', self.alface: '2'})
        textos, paginas = conteudo_pdf(servicos.pdf_previa(self.rede, SEMANA, modelo=self.modelo))
        texto = ''.join(textos)
        self.assertEqual((paginas, texto.count('(SEM PRE\\307O)')), (1, 3), 'uma folha, a falta nas três vias')
        self.assertIn('(PR\\311VIA \\227 N\\303O V\\301LIDO)', texto)
