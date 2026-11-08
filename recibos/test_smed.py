"""
Importação das planilhas originais da SMED e alterações da semana.

Testes sintéticos (sempre rodam) e testes com os anexos reais de outubro/2026, que rodam só com
RECIBOS_SMED_FONTES=/caminho/da/pasta extraída do pacote (originais_2026-09-24/, correcao_2026-09-30/, alteracoes_.../,
referencias/). Os arquivos reais não ficam no repositório.
"""

import io
import os
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse

from pedidos.models import Produto

from . import alteracoes as alt
from . import importacao as imp
from . import servicos, smed
from . import smed_servicos as ss
from .models import (AlteracaoItem, DecisaoColuna, Entrega, Escola, Importacao, ItemEntrega, LoteSmed, Modalidade,
                     ModeloRecibo, PrecoRede, Recibo, VinculoModalidade)
from .tests import MIDIA, Base

OUTUBRO = date(2026, 10, 1)
FONTES = os.environ.get('RECIBOS_SMED_FONTES', '')


def planilha_smed(grupo='EMEIS', produto='BRÓCOLIS', unidade='KG', colunas=('0,5 X', '1 X', '2 X'), escolas=None,
                  cronograma=None, titulo=None, linha0=6, coluna0=1, total_formula=True, unidade_cab=None):
    """Planilha no formato da SMED. `escolas` = [(nome, [valores por coluna])]; `cronograma` = [(data, texto)]."""
    from openpyxl import Workbook
    escolas = escolas if escolas is not None else [('EMEF Alfa', [2, 4, 7]), ('EMEF Gama', [4, 8, 15])]
    cronograma = cronograma if cronograma is not None else [(datetime(2026, 10, 26), f'ENTREGA DE 22 {unidade}')]
    livro = Workbook()
    aba = livro.active
    aba.title = produto
    c = coluna0
    aba.cell(linha0, c + 1, titulo or f'Planilha de Entrega de Gêneros {grupo}')
    r = linha0 + 3
    aba.cell(r, c + 1, grupo)
    aba.cell(r, c + 2, 'PRODUTO')
    aba.cell(r + 1, c + 2, produto)
    for k, rotulo in enumerate(colunas):
        aba.cell(r + 2, c + 2 + k, rotulo)
    aba.cell(r + 3, c, 'N°')
    aba.cell(r + 3, c + 1, 'ESCOLAS')
    aba.cell(r + 3, c + 2, unidade_cab if unidade_cab is not None else f'QUANTIDADE ({unidade})')
    linha = r + 4
    for n, (nome, valores) in enumerate(escolas, 1):
        aba.cell(linha, c, n)
        aba.cell(linha, c + 1, nome)
        for k, v in enumerate(valores):
            if v is not None:
                aba.cell(linha, c + 2 + k, v)
        linha += 1
    aba.cell(linha, c + 1, 'Total:')
    for k in range(len(colunas)):
        letra = aba.cell(1, c + 2 + k).column_letter
        if total_formula:
            aba.cell(linha, c + 2 + k, f'=SUM({letra}{r + 4}:{letra}{linha - 1})')
        else:
            aba.cell(linha, c + 2 + k, sum((v[k] or 0) for _, v in escolas))
    aba.cell(linha + 3, c, 'CRONOGRAMA DE ENTREGA')
    for n, (dia, texto) in enumerate(cronograma):
        aba.cell(linha + 7 + 2 * n, c, dia)
        aba.cell(linha + 7 + 2 * n, c + 1, texto)
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()


# ─── Leitor ──────────────────────────────────────────────────────────────────

class LeitorTests(Base):
    def test_le_a_celula_da_coluna_escolhida_e_nao_recalcula(self):
        lido = smed.ler(planilha_smed(), 'EMEIS BRÓCOLIS.xlsx')
        [c] = lido['cronograma']
        self.assertEqual((c['situacao'], c['coluna_escolhida']), ('automatica', '2'))
        linhas = {l['escola']: D(l['quantidade']) for l in smed.linhas(lido)}
        self.assertEqual(linhas, {'EMEF Alfa': D('7'), 'EMEF Gama': D('15')}, '2 X é o valor da célula, não 2 × 4')
        self.assertEqual(lido['colunas']['2']['rotulo'], '2 X')
        self.assertTrue(any('fórmula sem valor calculado' in a for a in lido['avisos']), 'total sem cache é avisado')

    def test_cabecalhos_em_outras_posicoes(self):
        lido = smed.ler(planilha_smed(linha0=2, coluna0=3, colunas=('1x', '1,5 X'), escolas=[('EMEF Alfa', [3, 4.5])],
                                      cronograma=[(datetime(2026, 10, 5), 'ENTREGA DE 4,5 KG')]), 'x.xlsx')
        self.assertEqual((lido['cronograma'][0]['coluna_escolhida'], lido['unidade']), ('1.5', 'KG'))

    def test_duas_colunas_compativeis_ficam_pendentes(self):
        lido = smed.ler(planilha_smed(colunas=('1 X', '2 X'), escolas=[('EMEF Alfa', [5, 5])],
                                      cronograma=[(datetime(2026, 10, 5), 'ENTREGA DE 5 KG')]), 'x.xlsx')
        self.assertEqual(lido['cronograma'][0]['situacao'], 'pendente')
        self.assertIn('Mais de uma coluna', lido['cronograma'][0]['motivo'])
        self.assertEqual(smed.linhas(lido), [], 'pendente não gera linha')

    def test_nenhuma_compativel_fica_pendente(self):
        lido = smed.ler(planilha_smed(cronograma=[(datetime(2026, 10, 5), 'ENTREGA DE 50 KG')]), 'x.xlsx')
        self.assertIn('Nenhuma coluna soma 50', lido['cronograma'][0]['motivo'])

    def test_total_arredondado_e_fracionado_em_unidades_fica_pendente(self):
        terco = 35 + 5 / 9
        lido = smed.ler(planilha_smed(produto='ALFACE', unidade='UNIDADE', colunas=('1 X',),
                                      escolas=[('EMEF Alfa', [terco]), ('EMEF Gama', [terco])],
                                      cronograma=[(datetime(2026, 10, 5), 'ENTREGA DE 71 UNIDADES')]), 'x.xlsx')
        item = lido['cronograma'][0]
        self.assertEqual(item['situacao'], 'pendente')
        self.assertIn('arredondamento', item['motivo'])
        self.assertEqual(item['candidatos'], ['1'])
        exata = smed.ler(planilha_smed(produto='ALFACE', unidade='UNIDADE', colunas=('1 X',),
                                       escolas=[('EMEF Alfa', [2.5]), ('EMEF Gama', [2.5])],
                                       cronograma=[(datetime(2026, 10, 5), 'ENTREGA DE 5 UNIDADES')]), 'x.xlsx')
        self.assertIn('fracionada', exata['cronograma'][0]['motivo'], 'soma exata, mas meio pé de alface')

    def test_titulo_diferente_do_grupo_da_tabela(self):
        lido = smed.ler(planilha_smed(grupo='EJA', titulo='Planilha de Entrega de Gêneros EMEFS'), 'x.xlsx')
        self.assertEqual(lido['grupo'], 'EJA')
        self.assertTrue(any('vale o da tabela' in a for a in lido['avisos']))

    def test_planilhas_invalidas(self):
        for conteudo, esperado in ((b'<html>nao e planilha</html>', 'legível'),
                                   (planilha_smed(cronograma=[]), 'cronograma sem datas'),
                                   (planilha_smed(colunas=('A', 'B', 'C')), 'multiplicadores'),
                                   (planilha_smed(escolas=[]), 'nenhuma escola')):
            with self.assertRaisesMessage(smed.PlanilhaInvalida, esperado):
                smed.ler(conteudo, 'x.xlsx')

    def test_valor_nao_numerico_e_negativo(self):
        with self.assertRaisesMessage(smed.PlanilhaInvalida, 'não é número'):
            smed.ler(planilha_smed(escolas=[('EMEF Alfa', ['muito', 4, 7])]), 'x.xlsx')
        with self.assertRaisesMessage(smed.PlanilhaInvalida, 'negativa'):
            smed.ler(planilha_smed(escolas=[('EMEF Alfa', [-1, 4, 7])]), 'x.xlsx')


# ─── Lote: recebimento, plano, aplicação ─────────────────────────────────────

@override_settings(MEDIA_ROOT=MIDIA)
class LoteTests(Base):
    def setUp(self):
        super().setUp()
        Modalidade.objects.filter(pk=self.m['emef'].pk).update(rotulos_planilha=['EMEFS'])
        Modalidade.objects.filter(pk=self.m['emei'].pk).update(rotulos_planilha=['EMEIS'])
        self.brocolis = Produto.objects.create(nome='BRÓCOLIS', unidade='kg')

    def receber(self, arquivos, competencia=OUTUBRO):
        return ss.receber_lote(self.rede, competencia, arquivos, self.adm, 'teste')

    def emefs(self, valores=(7, 15), datas=((26, 22),), **extra):
        return planilha_smed(grupo='EMEFS', escolas=[('EMEF Alfa', [2, 4, valores[0]]), ('EMEF Gama', [4, 8, valores[1]])],
                             cronograma=[(datetime(2026, 10, d), f'ENTREGA DE {t} KG') for d, t in datas], **extra)

    def test_mesmo_arquivo_nao_duplica_e_duplicata_no_lote_e_ignorada(self):
        conteudo = self.emefs()
        lote, avisos = self.receber([('EMEFS BRÓCOLIS.xlsx', conteudo), ('copia.xlsx', conteudo)])
        self.assertEqual(lote.arquivos.count(), 1)
        self.assertTrue(any('idêntico' in a for a in avisos))
        lote2, avisos2 = self.receber([('de novo.xlsx', conteudo)])
        self.assertEqual((lote2.arquivos.count(), Importacao.objects.filter(tipo='smed').count()), (0, 1))
        self.assertTrue(any('já tinha sido recebido' in a for a in avisos2))

    def test_zip_seguro(self):
        pacote = io.BytesIO()
        with zipfile.ZipFile(pacote, 'w') as z:
            z.writestr('../../etc/EMEFS BRÓCOLIS.xlsx', self.emefs())
            z.writestr('leia-me.txt', 'oi')
            z.writestr('pasta/', '')
        lote, avisos = self.receber([('fontes.zip', pacote.getvalue())])
        [i] = lote.arquivos.all()
        self.assertEqual(i.nome_original, 'etc/EMEFS BRÓCOLIS.xlsx', 'sem caminho para fora')
        self.assertTrue(i.arquivo.name.startswith('recibos/importacoes/'))
        self.assertTrue(any('leia-me.txt' in a for a in avisos))
        bomba = io.BytesIO()
        with zipfile.ZipFile(bomba, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('grande.xlsx', b'0' * (6 * 1024 * 1024))
        with self.assertRaisesMessage(ValidationError, 'compressão suspeita'):
            self.receber([('bomba.zip', bomba.getvalue())])
        with self.assertRaisesMessage(ValidationError, 'Nenhuma planilha'):
            self.receber([('virus.exe', b'MZ')])

    def test_escola_nao_identificada_bloqueia_e_sugere_sem_ligar_sozinha(self):
        conteudo = planilha_smed(grupo='EMEFS', escolas=[('E.M.E.F. Alfa', [2, 4, 7])],
                                 cronograma=[(datetime(2026, 10, 26), 'ENTREGA DE 7 KG')])
        lote, _ = self.receber([('EMEFS BRÓCOLIS.xlsx', conteudo)])
        plano = ss.planejar_lote(lote)
        [n] = plano['nao_identificadas']
        self.assertEqual(n['sugestoes'][0], self.alfa)
        with self.assertRaisesMessage(ValidationError, 'Resolva antes de aplicar'):
            ss.aplicar_lote(lote, self.adm)
        self.assertFalse(Entrega.objects.exists())
        imp.confirmar_nome(self.rede, 'E.M.E.F. Alfa', self.alfa, self.adm)
        ss.aplicar_lote(lote, self.adm)
        item = ItemEntrega.objects.get()
        self.assertEqual((item.quantidade, item.quantidade_original, item.multiplicador, item.unidade_fonte),
                         (D('7'), D('7'), '2', 'KG'))
        self.assertIn('EMEFS BRÓCOLIS.xlsx', item.fonte)
        self.assertEqual(item.importacao.lote, lote)

    def test_grupo_e_produto_sem_correspondencia(self):
        lote, _ = self.receber([('ABEMGRA COUVE.xlsx', planilha_smed(grupo='ABEMGRA', produto='COUVE'))])
        p = ss.planejar_lote(lote)['pendencias']
        self.assertTrue(any('grupo "ABEMGRA"' in x for x in p), 'ABEMGRA não é ligada a nada sozinha')
        self.assertTrue(any('produto "COUVE"' in x for x in p))

    def test_unidade_invalida(self):
        lote, _ = self.receber([('EMEFS BRÓCOLIS.xlsx', self.emefs(unidade_cab='QUANTIDADE (CAIXA)'))])
        self.assertTrue(any('unidade "CAIXA"' in x for x in ss.planejar_lote(lote)['pendencias']))

    def test_unidade_so_no_cronograma(self):
        lote, _ = self.receber([('EMEFS BRÓCOLIS.xlsx', self.emefs(unidade_cab='QUANTIDADE'))])
        plano = ss.planejar_lote(lote)
        self.assertEqual(plano['pendencias'], [])
        self.assertTrue(any('tirada do cronograma' in a for a in plano['avisos']))

    def test_data_fora_da_competencia(self):
        lote, _ = self.receber([('EMEFS BRÓCOLIS.xlsx', planilha_smed(
            grupo='EMEFS', cronograma=[(datetime(2026, 5, 4), 'ENTREGA DE 22 KG')]))])
        self.assertTrue(any('fora da competência' in x for x in ss.planejar_lote(lote)['pendencias']))

    def test_decisao_de_coluna_e_arredondamento(self):
        terco = 35 + 5 / 9
        conteudo = planilha_smed(grupo='EMEFS', produto='ALFACE', unidade='UNIDADE', colunas=('1 X',),
                                 escolas=[('EMEF Alfa', [terco]), ('EMEF Gama', [terco])],
                                 cronograma=[(datetime(2026, 10, 26), 'ENTREGA DE 71 UNIDADES')])
        lote, _ = self.receber([('EMEFS ALFACE.xlsx', conteudo)])
        i = lote.arquivos.get()
        self.assertTrue(any('Escolha a coluna' in x for x in ss.planejar_lote(lote)['pendencias']))
        with self.assertRaisesMessage(ValidationError, 'Explique'):
            ss.decidir_coluna(i, date(2026, 10, 26), '1', DecisaoColuna.INTEIRO, 'ok', self.adm)
        ss.decidir_coluna(i, date(2026, 10, 26), '1', DecisaoColuna.INTEIRO, 'como a COOPEMA arredonda', self.adm)
        ss.aplicar_lote(lote, self.adm)
        item = ItemEntrega.objects.get(entrega__escola=self.alfa)
        self.assertEqual((item.quantidade, item.quantidade_fonte), (D('36'), str(D(repr(terco)))))
        self.assertEqual(i.decisoes.get().decidido_por, self.adm)

    def test_aplicar_uma_vez_so_e_dentro_da_permissao(self):
        lote, _ = self.receber([('EMEFS BRÓCOLIS.xlsx', self.emefs())])
        ss.aplicar_lote(lote, self.adm)
        with self.assertRaisesMessage(ValidationError, 'já está aplicado'):
            ss.aplicar_lote(lote, self.adm)
        self.assertEqual(ItemEntrega.objects.count(), 2)

    def test_revisao_com_escopo_so_das_datas_e_do_cronograma_inteiro(self):
        lote, _ = self.receber([('EMEFS BRÓCOLIS.xlsx', self.emefs(datas=((19, 22), (26, 22))))])
        ss.aplicar_lote(lote, self.adm)
        self.assertEqual(Entrega.objects.count(), 4)
        corrigida = self.emefs(valores=(9, 15), datas=((26, 24),))
        lote2, avisos = self.receber([('EMEFS BRÓCOLIS.xlsx', corrigida)])
        i2 = lote2.arquivos.get()
        self.assertEqual((i2.revisao, i2.substitui.lote, any('versão 2' in a for a in avisos)), (2, lote, True))
        versoes = {v['data']: v['situacao'] for v in ss.comparar_versoes(i2)}
        self.assertEqual(versoes, {'2026-10-19': 'removida', '2026-10-26': 'alterada'})
        so_datas = ss.planejar_lote(lote2)
        self.assertEqual(so_datas['contagem'], {'novo': 0, 'alterado': 1, 'inalterado': 1, 'excluido': 0},
                         'escopo padrão: 19/10 fica como estava')
        tudo = ss.planejar_lote(lote2, {i2.pk: 'tudo'})
        self.assertEqual(tudo['contagem']['excluido'], 2)
        with self.assertRaisesMessage(ValidationError, 'informe o motivo'):
            ss.aplicar_lote(lote2, self.adm)
        ss.aplicar_lote(lote2, self.adm, motivo='Correção da SMED de 30/09')
        alfa19 = ItemEntrega.objects.get(entrega__escola=self.alfa, entrega__data=date(2026, 10, 19))
        alfa26 = ItemEntrega.objects.get(entrega__escola=self.alfa, entrega__data=date(2026, 10, 26))
        self.assertEqual((alfa19.quantidade, alfa26.quantidade), (D('7'), D('9')))
        self.assertEqual(alfa26.history.count(), 2, 'versão anterior preservada no histórico')

    def test_planilha_nova_nao_muda_entrega_com_recibo_emitido(self):
        lote, _ = self.receber([('EMEFS BRÓCOLIS.xlsx', self.emefs())])
        ss.aplicar_lote(lote, self.adm)
        PrecoRede.objects.create(rede=self.rede, produto=self.brocolis, unidade='KG', preco=D('10'), inicio=date(2026, 1, 1))
        self.publicar()
        emitidos, _ = servicos.emitir(self.rede, date(2026, 10, 26), self.adm)
        self.assertEqual(len(emitidos), 2)
        lote2, _ = self.receber([('EMEFS BRÓCOLIS.xlsx', self.emefs(valores=(9, 15), datas=((26, 24),)))])
        plano = ss.planejar_lote(lote2)
        self.assertEqual(plano['pendencias'], [])
        self.assertTrue(any('recibo emitido' in c for c in plano['conflitos']))
        with self.assertRaisesMessage(ValidationError, 'mudaria'):
            ss.aplicar_lote(lote2, self.adm, motivo='nova versão da SMED')
        self.assertEqual(Recibo.objects.get(escola=self.alfa).dados['itens'][0]['quantidade'], '7.000')

    def test_duas_planilhas_do_mesmo_grupo_e_produto_no_lote(self):
        lote, _ = self.receber([('a.xlsx', self.emefs()), ('b.xlsx', self.emefs(valores=(8, 15)))])
        self.assertTrue(any('Duas planilhas do mesmo grupo' in x for x in ss.planejar_lote(lote)['pendencias']))

    def test_unidade_da_planilha_diferente_do_preco(self):
        couve = Produto.objects.create(nome='ESPINAFRE', unidade='maço')
        PrecoRede.objects.create(rede=self.rede, produto=couve, unidade='UN', preco=D('4.04'), inicio=date(2026, 1, 1))
        lote, _ = self.receber([('EMEFS ESPINAFRE.xlsx', planilha_smed(grupo='EMEFS', produto='ESPINAFRE', unidade='MOLHOS',
                                                                      colunas=('1 X',), escolas=[('EMEF Alfa', [6])],
                                                                      cronograma=[(datetime(2026, 10, 26), 'ENTREGA DE 6 MOLHOS')]))])
        ss.aplicar_lote(lote, self.adm)
        self.publicar()
        _, pulados = servicos.emitir(self.rede, date(2026, 10, 26), self.adm)
        self.assertIn('está em MOLHO e o preço em UN', pulados[0][1])
        PrecoRede.objects.filter(produto=couve).update(unidades_aceitas=['MOLHO'])
        emitidos, _ = servicos.emitir(self.rede, date(2026, 10, 26), self.adm)
        self.assertEqual(emitidos[0].dados['itens'][0]['unidade'], 'UN')

    def test_consolidacao_por_programa_da_nfe(self):
        self.sem_nf_de_teste()
        lote, _ = self.receber([('EMEFS BRÓCOLIS.xlsx', self.emefs())])
        ss.aplicar_lote(lote, self.adm)
        PrecoRede.objects.create(rede=self.rede, produto=self.brocolis, unidade='KG', preco=D('10'), inicio=date(2026, 1, 1))
        c = servicos.consolidacoes(servicos.recibos_esperados(self.rede, date(2026, 10, 26))['itens'])
        self.assertEqual(c['por_programa_nfe'], {'sem programa da NF-e': D('220')})
        self.assertTrue(c['alertas'])


# ─── Alterações da semana ────────────────────────────────────────────────────

@override_settings(MEDIA_ROOT=MIDIA)
class AlteracaoTests(Base):
    def setUp(self):
        super().setUp()
        self.e = self.entrega(self.alfa, self.m['emef'], {self.alface: '10', self.beterraba: '4'})
        self.alteracao, _ = alt.registrar(self.rede, date(2026, 10, 26), 'cancelamento.doc', b'documento', 'e-mail 21/10', self.adm)

    def propor(self, tipo, **extra):
        extra.setdefault('texto', 'trecho do documento')
        if 'escola' not in extra and tipo != AlteracaoItem.OBSERVAR:
            extra.setdefault('modalidade', self.m['emef'])   # Alfa recebe EMEF e EJA: a modalidade é obrigatória
        return alt.propor(self.alteracao, self.adm, tipo=tipo, escola=extra.pop('escola', self.alfa), **extra)

    def test_documento_repetido_nao_duplica(self):
        mesmo, nova = alt.registrar(self.rede, date(2026, 10, 26), 'outro nome.doc', b'documento', 'e-mail 21/10', self.adm)
        self.assertEqual((mesmo, nova), (self.alteracao, False))

    def test_proposta_nao_muda_nada_ate_aplicar_e_descartar_nao_tem_efeito(self):
        item = self.propor(AlteracaoItem.CANCELAR_PRODUTO, produto=self.alface)
        self.assertEqual((item.antes, item.depois), ({'quantidade': '10.000'}, {'quantidade': '0'}))
        self.assertEqual(self.e.itens.get(produto=self.alface).quantidade, D('10'))
        alt.descartar(item, self.adm)
        self.assertEqual(self.e.itens.get(produto=self.alface).quantidade, D('10'))
        with self.assertRaisesMessage(ValidationError, 'já está descartada'):
            alt.aplicar(item, self.adm)

    def test_os_cinco_tipos(self):
        alt.aplicar(self.propor(AlteracaoItem.CANCELAR_PRODUTO, produto=self.alface), self.adm)
        alt.aplicar(self.propor(AlteracaoItem.REDUZIR, produto=self.beterraba, fator=D('0.5')), self.adm)
        brocolis = Produto.objects.create(nome='BRÓCOLIS', unidade='kg')
        alt.aplicar(self.propor(AlteracaoItem.FIXAR, produto=brocolis, quantidade=D('0.5')), self.adm)
        q = {i.produto.nome: (i.quantidade, i.quantidade_original) for i in self.e.itens.all()}
        self.assertEqual(q, {'ALFACE': (D('0'), D('10')), 'BETERRABA': (D('2'), D('4')), 'BRÓCOLIS': (D('0.5'), D('0'))})
        nova = self.propor(AlteracaoItem.FIXAR, escola=self.gama, modalidade=self.m['emef'], produto=self.beterraba,
                           quantidade=D('3'))
        alt.aplicar(nova, self.adm)
        self.assertEqual(Entrega.objects.get(escola=self.gama).itens.get().quantidade, D('3'), 'cria a entrega que faltava')
        obs = self.propor(AlteracaoItem.OBSERVAR, texto='RECLAMAÇÕES: nenhuma')
        alt.aplicar(obs, self.adm)
        alt.aplicar(self.propor(AlteracaoItem.CANCELAR_ESCOLA), self.adm)
        self.e.refresh_from_db()
        self.assertEqual(self.e.status, Entrega.CANCELADA)

    def test_validacoes(self):
        with self.assertRaisesMessage(ValidationError, 'fator entre 0 e 1'):
            self.propor(AlteracaoItem.REDUZIR, produto=self.alface, fator=D('2'))
        with self.assertRaisesMessage(ValidationError, 'Informe o produto'):
            self.propor(AlteracaoItem.CANCELAR_PRODUTO)
        with self.assertRaisesMessage(ValidationError, 'recebe em 2 modalidades'):
            alt.propor(self.alteracao, self.adm, tipo=AlteracaoItem.CANCELAR_ESCOLA, escola=self.alfa, texto='cancelar a escola')
        couve = Produto.objects.create(nome='COUVE', unidade='un')
        item = self.propor(AlteracaoItem.CANCELAR_PRODUTO, produto=couve, modalidade=self.m['emef'])
        with self.assertRaisesMessage(ValidationError, 'nada a cancelar'):
            alt.aplicar(item, self.adm)

    def test_recibo_emitido_nao_muda(self):
        self.publicar()
        servicos.emitir(self.rede, date(2026, 10, 26), self.adm)
        item = self.propor(AlteracaoItem.CANCELAR_PRODUTO, produto=self.alface, modalidade=self.m['emef'])
        with self.assertRaisesMessage(ValidationError, 'Anule o recibo antes'):
            alt.aplicar(item, self.adm)
        self.assertEqual(self.e.itens.get(produto=self.alface).quantidade, D('10'))


# ─── Telas e permissões ──────────────────────────────────────────────────────

@override_settings(MEDIA_ROOT=MIDIA)
class TelasSmedTests(Base):
    def test_permissoes(self):
        for usuario, esperado in ((self.adm, 200), (self.direcao, 403), (self.tesoureiro, 403), (self.operador, 403)):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(reverse('recibos_lotes')).status_code, esperado, usuario.username)
            self.assertEqual(self.client.get(reverse('recibos_alteracoes')).status_code, esperado, usuario.username)

    def test_fluxo_pela_tela(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        Modalidade.objects.filter(pk=self.m['emef'].pk).update(rotulos_planilha=['EMEFS'])
        Produto.objects.create(nome='BRÓCOLIS', unidade='kg')
        self.client.force_login(self.adm)
        conteudo = planilha_smed(grupo='EMEFS', escolas=[('E.M.E.F. Alfa', [2, 4, 7])],
                                 cronograma=[(datetime(2026, 10, 26), 'ENTREGA DE 7 KG')])
        resposta = self.client.post(reverse('recibos_lotes'), {
            'rede': self.rede.codigo, 'competencia': '2026-10', 'descricao': 'e-mail 24/09',
            'arquivos': [SimpleUploadedFile('EMEFS BRÓCOLIS.xlsx', conteudo)]}, follow=True)
        self.assertContains(resposta, 'Confirmar nomes')
        self.assertContains(resposta, 'ENTREGA DE 7 KG')
        lote = LoteSmed.objects.get()
        self.client.post(reverse('recibos_lote', args=[lote.pk]), {'acao': 'nomes', 'nome_0': self.alfa.pk})
        self.client.post(reverse('recibos_lote', args=[lote.pk]), {'acao': 'aplicar'})
        self.assertEqual(ItemEntrega.objects.get().quantidade, D('7'))
        resposta = self.client.post(reverse('recibos_alteracoes'), {
            'rede': self.rede.codigo, 'semana': '2026-10-26', 'fonte': 'e-mail 21/10',
            'documento': SimpleUploadedFile('cancelamento.doc', b'doc')}, follow=True)
        a = self.alteracao = resposta.context['a']
        self.client.post(reverse('recibos_alteracao', args=[a.pk]), {
            'acao': 'propor', 'tipo': 'reduzir', 'escola': self.alfa.pk, 'modalidade': self.m['emef'].pk,
            'produto': Produto.objects.get(nome='BRÓCOLIS').pk, 'fator': '0,5', 'texto': 'reduzir metade do brócolis'})
        item = AlteracaoItem.objects.get()
        self.client.post(reverse('recibos_alteracao', args=[a.pk]), {'acao': 'aplicar', 'item': item.pk})
        self.assertEqual(ItemEntrega.objects.get().quantidade, D('3.5'))


# ─── Anexos reais de outubro/2026 (opcional) ─────────────────────────────────

def _real(caminho):
    return open(os.path.join(FONTES, caminho), 'rb').read()


class AnexosReaisTests(Base):
    def setUp(self):
        if not FONTES or not os.path.isdir(os.path.join(FONTES, 'originais_2026-09-24')):
            self.skipTest('RECIBOS_SMED_FONTES não informado')
        super().setUp()

    def test_os_28_arquivos(self):
        pasta = os.path.join(FONTES, 'originais_2026-09-24')
        lidos = [smed.ler(_real(f'originais_2026-09-24/{n}'), n) for n in sorted(os.listdir(pasta))]
        self.assertEqual(len(lidos), 28)
        self.assertEqual({l['grupo'] for l in lidos}, {'ABEMGRA', 'EJA', 'EMEFS', 'EMEIS', 'FILANTRÓPICAS II', 'QUILOMBOLAS'})
        pendentes = sorted((l['arquivo'], c['data']) for l in lidos for c in l['cronograma'] if c['situacao'] == 'pendente')
        self.assertEqual(pendentes, [('EMEFS ALFACE.xlsx', '2026-10-05'), ('EMEFS ALFACE.xlsx', '2026-10-19'),
                                     ('EMEFS ALFACE.xlsx', '2026-10-26')])

    def test_emeis_brocolis(self):
        l = smed.ler(_real('originais_2026-09-24/EMEIS BRÓCOLIS.xlsx'), 'EMEIS BRÓCOLIS.xlsx')
        dia = next(c for c in l['cronograma'] if c['data'] == '2026-10-26')
        self.assertEqual((dia['total'], dia['coluna_escolhida'], l['colunas']['2']['rotulo']), ('114', '2', '2 X'))
        q = {x['escola'].strip(): D(x['quantidade']) for x in smed.linhas(l) if x['data'] == '2026-10-26'}
        self.assertEqual((q['EMEI Barnabé'], q['EMEI Favo de Mel']), (D('7'), D('15')))

    def test_eja_tempero_verde(self):
        l = smed.ler(_real('originais_2026-09-24/EJA TEMPERO VERDE.xlsx'), 'EJA TEMPERO VERDE.xlsx')
        linhas = smed.linhas(l)
        self.assertEqual((len(linhas), sum(D(x['quantidade']) for x in linhas), l['unidade']), (6, D('30'), 'MOLHO'))
        self.assertEqual({x['data'] for x in linhas}, {'2026-10-26'})

    def test_emefs_alface_arredondamento(self):
        l = smed.ler(_real('originais_2026-09-24/EMEFS ALFACE.xlsx'), 'EMEFS ALFACE.xlsx')
        self.assertAlmostEqual(float(l['colunas']['1']['soma']), 914.667, places=3)
        self.assertTrue(all(c['situacao'] == 'pendente' and c['total'] == '915' for c in l['cronograma']))

    def test_batata_doce_original_e_correcao(self):
        o = smed.ler(_real('originais_2026-09-24/EMEFS BATATA DOCE.xlsx'), 'o.xlsx')
        c = smed.ler(_real('correcao_2026-09-30/EMEFS BATATA DOCE.xlsx'), 'c.xlsx')
        self.assertEqual(([x['data'] for x in o['cronograma']], [x['data'] for x in c['cronograma']]),
                         (['2026-05-04'], ['2026-10-05']), 'só a data mudou (dia e mês trocados no original)')
        self.assertEqual(o['escolas'], c['escolas'])


@override_settings(MEDIA_ROOT=MIDIA)
class PontaAPontaRealTests(Base):
    """Os 28 originais + correção de 30/09 + documento de 21/10 → programação de 26/10 igual ao consolidado da COOPEMA."""

    def setUp(self):
        if not FONTES or not os.path.exists(os.path.join(FONTES, 'referencias', 'Recibos - 26-10.xlsx')):
            self.skipTest('RECIBOS_SMED_FONTES não informado')
        super().setUp()

    def test_outubro_completo(self):
        import re
        from openpyxl import load_workbook
        from openpyxl.utils import column_index_from_string
        from .models import normalizar
        rede = self.rede
        # só o roteiro real: as escolas sintéticas da Base ocupariam posições no bloco de numeração
        VinculoModalidade.objects.filter(escola__in=[self.alfa, self.beta, self.gama]).delete()
        consolidado = _real('referencias/Recibos - 26-10.xlsx')
        i_cad, _ = imp.receber_arquivo(rede, 'cadastros', 'Recibos - 26-10.xlsx', consolidado, self.adm)
        plano = imp.planejar_cadastros(rede, imp.ler_cadastros(consolidado))
        imp.aplicar_cadastros(i_cad, self.adm, {l['escola']: (f'igual:{l["parecidas"][0]}' if normalizar(l['escola']).endswith('- eja')
                                                              else 'nova') for l in plano['confirmar']})
        for codigo, rotulos in {'emef': ['EMEFS'], 'emei': ['EMEIS'], 'filantropica-i': ['ABEMGRA'],
                                'filantropica-ii': ['FILANTRÓPICAS II']}.items():
            Modalidade.objects.filter(rede=rede, codigo=codigo).update(rotulos_planilha=rotulos)
        for nome in ('BATATA DOCE', 'BRÓCOLIS', 'ESPINAFRE', 'TEMPERO VERDE'):
            Produto.objects.get_or_create(nome=nome, defaults={'unidade': 'kg'})
        # gabarito de nomes: cada bloco da aba RECIBOS/EJA aponta, por fórmula, a coluna da aba PEDIDOS que usa
        wf, wv = load_workbook(io.BytesIO(consolidado)), load_workbook(io.BytesIO(consolidado), data_only=True)
        lido = imp.ler_semana(consolidado)
        coluna_escola = {}
        for aba in ('RECIBOS', 'EJA'):
            r0 = 0
            while wv[aba].cell(r0 + 6, 2).value:
                m = re.search(r'PEDIDOS!\$?([A-Z]+)\$?\d+', str(wf[aba].cell(r0 + 11, 8).value))
                if m:   # bloco com a fórmula apontando a coluna da aba PEDIDOS
                    coluna_escola[column_index_from_string(m.group(1))] = ' '.join(str(wv[aba].cell(r0 + 6, 2).value).split())
                r0 += 69
        gabarito = {normalizar(lido['escolas'][c]): n for c, n in coluna_escola.items() if c in lido['escolas']}
        pasta = os.path.join(FONTES, 'originais_2026-09-24')
        lote, _ = ss.receber_lote(rede, OUTUBRO, [(n, _real(f'originais_2026-09-24/{n}')) for n in sorted(os.listdir(pasta))],
                                  self.adm, 'e-mail 24/09/2026')
        acertos = 0
        for n in ss.planejar_lote(lote)['nao_identificadas']:
            escola = imp.achar_escola(rede, gabarito[normalizar(n['nome'])])
            acertos += bool(n['sugestoes'] and n['sugestoes'][0] == escola)
            imp.confirmar_nome(rede, n['nome'], escola, self.adm)
        self.assertEqual(acertos, 75, '1ª sugestão certa em todas (CEI Santo Aníbal incluída) — e ainda assim confirmada à mão')
        ss.descartar_arquivo(lote.arquivos.get(nome_original='EMEFS BATATA DOCE.xlsx'), self.adm, 'data 04/05/2026 fora de outubro')
        alface = lote.arquivos.get(nome_original='EMEFS ALFACE.xlsx')
        regra = ss.aplicar_regra_alface_emefs(alface, self.adm)   # decisão do gestor de 01/11/2026
        self.assertEqual(sum(feito for *_, feito in regra), 3, regra)
        self.assertEqual({(d.multiplicador, d.arredondamento) for d in alface.decisoes.all()}, {('1', DecisaoColuna.INTEIRO)})
        self.assertEqual(ss.planejar_lote(lote)['pendencias'], [])
        ss.aplicar_lote(lote, self.adm)
        lote2, _ = ss.receber_lote(rede, OUTUBRO, [('EMEFS BATATA DOCE.xlsx', _real('correcao_2026-09-30/EMEFS BATATA DOCE.xlsx'))],
                                   self.adm, 'e-mail 30/09/2026')
        self.assertEqual([v['situacao'] for v in ss.comparar_versoes(lote2.arquivos.get())], ['removida', 'nova'])
        ss.aplicar_lote(lote2, self.adm, motivo='Correção da data pela SMED em 30/09/2026')
        # documento de 21/10: as dez determinações, lançadas à mão
        a, _ = alt.registrar(rede, date(2026, 10, 26), 'cancelamento.doc',
                             _real('alteracoes_2026-10-21/cancelamento da semana de 26.10.2026.doc'), 'e-mail 21/10/2026', self.adm)
        E = lambda inicio: Escola.objects.get(rede=rede, nome__istartswith=inicio)
        P = lambda nome: Produto.objects.get(nome=nome)
        emei, emef = self.m['emei'], self.m['emef']
        for tipo, escola, mod, produto, extra in (
                ('cancelar_produto', 'EMEI Barnabé', emei, 'BETERRABA', {}), ('cancelar_produto', 'EMEI Mundo de Zacarias', emei, 'BATATA DOCE', {}),
                ('reduzir', 'EMEI Nossa Senhora dos Anjos', emei, 'BRÓCOLIS', {'fator': D('0.5')}),
                ('cancelar_produto', 'EMEI Olenca', emei, 'BETERRABA', {}), ('cancelar_produto', 'EMEI Olenca', emei, 'BATATA DOCE', {}),
                ('cancelar_produto', 'EMEI Prof', emei, 'BRÓCOLIS', {}), ('cancelar_produto', 'EMEF Bonsucesso', emef, 'ALFACE', {}),
                ('cancelar_produto', 'EMEF Jerônimo', emef, 'ALFACE', {}),
                ('fixar', 'EMEF Professora Mercedes', emef, 'BETERRABA', {'quantidade': D('3')}),
                ('fixar', 'EMEF Presidente João Goulart', emef, 'BRÓCOLIS', {'quantidade': D('0.5')}),
                ('fixar', 'EMEF Nossa Senhora Aparecida', emef, 'BRÓCOLIS', {'quantidade': D('0.5')})):
            alt.aplicar(alt.propor(a, self.adm, tipo=tipo, escola=E(escola), modalidade=mod, produto=P(produto),
                                   texto=f'{escola}: {tipo} {produto}', **extra), self.adm)
        self.assertEqual(AlteracaoItem.objects.filter(status='aplicada').count(), 11)
        # programação de 26/10 × aba PEDIDOS do consolidado
        grupo = {'abemgra': 'filantropica-i', 'filantopicas ii': 'filantropica-ii', 'emef': 'emef', 'emei': 'emei',
                 'quilombolas': 'quilombolas', 'eja': 'eja'}
        oficial = lambda nome: imp.achar_escola(rede, nome).nome
        esperado = {(oficial(coluna_escola[c]), grupo[normalizar(lido['grupos'][c])], dict(lido['produtos'])[l].upper()): q
                    for (l, c), q in lido['quantidades'].items()}
        obtido = {(i.entrega.escola.nome, i.entrega.modalidade.codigo, i.produto.nome.upper()): i.quantidade
                  for i in ItemEntrega.objects.filter(entrega__data=date(2026, 10, 26), entrega__status='programada',
                                                      quantidade__gt=0).select_related('entrega__escola', 'entrega__modalidade', 'produto')}
        self.assertEqual(len(esperado), 180)
        self.assertEqual(obtido, esperado)
        bonsucesso = ItemEntrega.objects.get(entrega__escola=E('EMEF Bonsucesso'), entrega__data=date(2026, 10, 26), produto=P('ALFACE'))
        self.assertEqual((bonsucesso.quantidade, bonsucesso.quantidade_original), (D('0'), D('13')))
        esperados = servicos.recibos_esperados(rede, date(2026, 10, 26))['itens']
        self.assertFalse([e for e in esperados if e['entrega'].escola.nome.startswith(('EMEF Bonsucesso', 'EMEF Jerônimo'))],
                         'sem alface (único item da semana), Bonsucesso e Jerônimo não têm recibo')
        # emissão: preços da aba PREÇO (dado de referência do ensaio), empenhos/NFs da aba PEDIDOS, numeração 6505
        from .models import DocumentosSemana, ModeloRecibo, SequenciaRecibo
        for linha in range(2, 15):
            nome, unidade, preco = (wv['PREÇO'].cell(linha, k).value for k in (1, 2, 3))
            if nome and preco is not None:
                produto, _ = Produto.objects.get_or_create(nome=nome, defaults={'unidade': unidade.lower()})
                p = PrecoRede.objects.filter(rede=rede, produto=produto, modalidade__isnull=True).first()  # Base já tem alface e beterraba
                if p is None:
                    p = ss.cadastrar_preco(rede, produto, None, unidade, str(preco), date(2026, 1, 1), self.direcao, 'aba PREÇO do consolidado')
                self.assertEqual((p.preco, p.unidade), (D(str(preco)), unidade))
                if unidade == 'UN' and ss.equivalencia_aprovada(rede, produto, 'MOLHO', 'UN'):   # só ESPINAFRE e TEMPERO VERDE
                    ss.aceitar_unidade(p, 'MOLHO', self.direcao, 'decisão do gestor de 01/11/2026')
                elif unidade == 'UN':
                    with self.assertRaises(ValidationError, msg=nome):
                        ss.aceitar_unidade(p, 'MOLHO', self.direcao, 'fora do escopo aprovado')
        rotulos_doc = {'FILANTRÓPICAS': ['filantropica-i', 'filantropica-ii'], 'EMEF': ['emef'], 'EMEIS': ['emei'],
                       'QUILOMBOLAS': ['quilombolas'], 'EJA': ['eja']}
        for d in lido['documentos']:
            for codigo in rotulos_doc[d['rotulo']]:
                DocumentosSemana.objects.update_or_create(rede=rede, data=date(2026, 10, 26), modalidade=self.m[codigo],
                                                          defaults={'empenhos': d['empenhos'], 'notas': d['notas']})
        SequenciaRecibo.objects.filter(rede=rede).update(proximo=6505)   # a Base já cria a numeração (modo roteiro)
        self.publicar()
        # gate fiscal: as NFs 32565541–46 da aba PEDIDOS não estão no sistema → nada é emitido definitivamente
        self.sem_nf_de_teste()
        emitidos, pulados = servicos.emitir(rede, date(2026, 10, 26), self.adm)
        self.assertEqual((len(emitidos), len(pulados)), (0, 102))
        self.assertTrue(all('não conferida' in m and 'não localizada' in m for _, m in pulados))
        self.assertFalse(Recibo.objects.filter(rede=rede).exists())
        # ENSAIO SINTÉTICO: os vínculos abaixo NÃO comprovam empenhos/programas
        # das NF-e históricas. Servem apenas para testar quantidades e numeração.
        from fiscal.models import Nota
        numeros = sorted({int(n) for d in lido['documentos'] for n in re.split(r'[;,\s]+', str(d['notas'])) if n})
        self.assertEqual(numeros, list(range(32565541, 32565547)))
        nota = self.nf_de_teste(numeros[0], modalidades=tuple(self.m))
        empenho_sintetico = '999999/2099'
        DocumentosSemana.objects.filter(rede=rede, data=date(2026, 10, 26)).update(empenhos=empenho_sintetico)
        nota.empenho_numero = empenho_sintetico
        nota.informacoes = 'NF FICTÍCIA DO ENSAIO; SEM VALIDADE OU COMPROVAÇÃO HISTÓRICA'
        nota.save()
        for n in numeros[1:]:
            nota.pk, nota.numero = None, n
            nota.save()
        self.assertEqual(Nota.objects.filter(numero__in=numeros).count(), 6)
        emitidos, pulados = servicos.emitir(rede, date(2026, 10, 26), self.adm)
        self.assertEqual((len(emitidos), len(pulados)), (96, 6))
        self.assertTrue(all('TEMPERO VERDE: sem preço' in m for _, m in pulados), 'os 6 da EJA esperam o preço')
        numero_excel = {}
        for aba in ('RECIBOS', 'EJA'):
            r0 = 0
            while wv[aba].cell(r0 + 6, 2).value:
                escola = imp.achar_escola(rede, ' '.join(str(wv[aba].cell(r0 + 6, 2).value).split()))
                if escola:   # blocos do Excel sem escola do roteiro desta semana ficam de fora
                    numero_excel[(escola.nome, aba == 'EJA')] = wv[aba].cell(r0 + 4, 11).value
                r0 += 69
        self.assertEqual({r.numero for r in emitidos},
                         {numero_excel[(r.escola.nome, r.modalidade.codigo == 'eja')] for r in emitidos})
        aires = E('EMEF Antônio Aires')
        emef = next(r for r in emitidos if r.escola == aires)
        eja = next(e for e in esperados if e['entrega'].escola == aires and e['entrega'].modalidade.codigo == 'eja')
        self.assertEqual((emef.numero, emef.dados['rota'], eja['dados']['rota']), (6591, 3, 4))
        # decisão do gestor de 01/11/2026: Antônio Aires na rota 3 também na EJA (escola indicada pela chave interna)
        por_rota = lambda: servicos.consolidacoes(servicos.recibos_esperados(rede, date(2026, 10, 26))['itens'])['por_rota']
        qtd_rota = lambda: {k: sum(i.quantidade for i in ItemEntrega.objects.filter(
            entrega__data=date(2026, 10, 26), entrega__status='programada', entrega__rota__numero=k)) for k in range(1, 6)}
        antes, qtd_antes = por_rota(), qtd_rota()
        qtd_eja = sum(i.quantidade for i in ItemEntrega.objects.filter(entrega=eja['entrega']))
        saida = io.StringIO()
        from django.core.management import call_command
        call_command('aplicar_decisoes_gestor', '--executar', '--usuario', self.direcao.username,
                     '--escola-aires', str(aires.pk), stdout=saida)
        vinc = {v.modalidade.codigo: v.rota.numero for v in aires.vinculos.select_related('modalidade', 'rota')}
        self.assertEqual(vinc, {'emef': 3, 'eja': 3}, saida.getvalue())
        eja['entrega'].refresh_from_db()
        self.assertEqual(eja['entrega'].rota.numero, 3, 'a entrega de 26/10 da EJA (sem recibo) acompanha')
        emef.refresh_from_db()
        self.assertEqual((emef.numero, emef.dados['rota']), (6591, 3), 'o recibo emitido não muda')
        qtd_depois = qtd_rota()
        self.assertEqual({k: qtd_depois[k] - qtd_antes[k] for k in qtd_antes if qtd_depois[k] != qtd_antes[k]},
                         {3: qtd_eja, 4: -qtd_eja}, 'só a EJA da Antônio Aires sai da 4 e entra na 3')
        depois = por_rota()
        self.assertEqual({k for k in set(antes) | set(depois) if antes.get(k) != depois.get(k)} <= {3, 4}, True)
        self.assertEqual(sum(antes.values()), sum(depois.values()))
        self.assertEqual(sum(1 for v in VinculoModalidade.objects.filter(escola__rede=rede).exclude(escola=aires)
                             if v.history.filter(history_user=self.direcao).exists()), 0, 'outras escolas intocadas')
