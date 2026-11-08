"""
Recibos de entrega: importação, conferência de nomes, emissão numerada, reimpressão congelada, modelos por rede,
três vias na mesma folha A4 e permissões. Dados sintéticos (nenhuma planilha real no repositório); o ensaio com a
planilha real de 26/10/2026 roda se RECIBOS_PLANILHA_REFERENCIA apontar para ela.
"""

import io
import os
import re
import tempfile
import zlib
from datetime import date
from decimal import Decimal as D

from django.contrib import admin
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from pedidos.models import MembroEquipe, Produto

from . import importacao as imp
from . import render, servicos
from .models import (DocumentosSemana, Entrega, Escola, Importacao, ItemEntrega, Modalidade, ModeloRecibo,
                     NomeAlternativo, NumeracaoSemana, PrecoRede, Recibo, Rede, Rota, SequenciaRecibo, VinculoModalidade)

SEMANA = date(2026, 10, 26)
MIDIA = tempfile.mkdtemp(prefix='recibos-teste-')


def conteudo_pdf(pdf):
    """Texto dos fluxos de conteúdo do PDF (descomprimidos) e o número de páginas."""
    textos = []
    import base64
    for bruto in re.findall(rb'stream\r?\n(.*?)endstream', pdf, re.S):
        bruto = bruto.strip()
        for tentativa in (lambda b: zlib.decompress(base64.a85decode(b, adobe=False) if b.endswith(b'~>') is False
                                                    else base64.a85decode(b[:-2])),
                          zlib.decompress):
            try:
                textos.append(tentativa(bruto).decode('latin-1'))
                break
            except Exception:
                continue
    return textos, len(re.findall(rb'/Type /Page[^s]', pdf))


def planilha_semana(escolas_por_grupo, produtos, quantidades, semana=SEMANA, documentos=None):
    """Monta uma aba PEDIDOS como a da COOPEMA: grupos na linha 1, numeração na 2, escolas na 3, produtos na coluna A."""
    from openpyxl import Workbook
    livro = Workbook()
    aba = livro.active
    aba.title = 'PEDIDOS'
    col, colunas = 2, {}
    for grupo, escolas in escolas_por_grupo:
        aba.cell(1, col, grupo)
        for nome in escolas:
            aba.cell(2, col, col - 1)
            aba.cell(3, col, nome)
            colunas[nome] = col
            col += 1
    for i, produto in enumerate(produtos):
        aba.cell(4 + i, 1, produto)
    for (escola, produto), qtd in quantidades.items():
        aba.cell(4 + produtos.index(produto), colunas[escola], qtd)
    extra = col + 2
    aba.cell(3, extra, 'SEMANA\n\n(colocar data)')
    aba.cell(3, extra + 1, 'Nº EMPENHOS\n\n(...)')
    aba.cell(3, extra + 2, 'NOTAS FISCAIS\n\n(...)')
    aba.cell(4, extra, semana)
    linha = 4
    for rotulo, empenhos, notas in (documentos or []):
        aba.cell(linha, extra + 1, rotulo)
        aba.cell(linha + 1, extra + 1, empenhos)
        aba.cell(linha + 1, extra + 2, notas)
        linha += 2
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()


def planilha_cadastros(linhas):
    from openpyxl import Workbook
    livro = Workbook()
    aba = livro.active
    aba.title = 'CADASTROS'
    for c, titulo in enumerate(['MODALIDADE', 'ESCOLA', 'ENDEREÇO', 'N° ROTA', 'N° RECIBO'], 1):
        aba.cell(2, c, titulo)
    for r, (modalidade, escola, endereco, rota) in enumerate(linhas, 4):
        for c, v in enumerate([modalidade, escola, endereco, rota], 1):
            aba.cell(r, c, v)
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()


@override_settings(MEDIA_ROOT=MIDIA)
class Base(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.adm = self._equipe('adm', 'administrativo')
        self.direcao = self._equipe('direcao', 'direcao')
        self.tesoureiro = self._equipe('tes', 'tesoureiro')
        self.operador = self._equipe('ze', 'operador')
        self.rede = Rede.objects.get(codigo=Rede.MUNICIPAL_GRAVATAI)
        self.estadual = Rede.objects.get(codigo=Rede.ESTADUAL_RS)
        self.m = {m.codigo: m for m in self.rede.modalidades.all()}
        self.r1, _ = Rota.objects.get_or_create(rede=self.rede, numero=1)
        self.r2, _ = Rota.objects.get_or_create(rede=self.rede, numero=2)
        self.alfa = Escola.objects.create(rede=self.rede, nome='EMEF Alfa', endereco='Fone: 3490-0000 End: Rua A, 1',
                                          rota_padrao=self.r1)
        self.beta = Escola.objects.create(rede=self.rede, nome='EMEI Beta', endereco='Rua B, 2', rota_padrao=self.r1)
        self.gama = Escola.objects.create(rede=self.rede, nome='EMEF Gama', endereco='Rua C, 3', rota_padrao=self.r2)
        VinculoModalidade.objects.create(escola=self.alfa, modalidade=self.m['emef'], ordem=1)
        VinculoModalidade.objects.create(escola=self.beta, modalidade=self.m['emei'], ordem=2)
        VinculoModalidade.objects.create(escola=self.gama, modalidade=self.m['emef'], ordem=3)
        VinculoModalidade.objects.create(escola=self.alfa, modalidade=self.m['eja'], ordem=4, rota=self.r2)
        self.alface = Produto.objects.create(nome='ALFACE', unidade='unidade')
        self.beterraba = Produto.objects.create(nome='BETERRABA', unidade='kg')
        PrecoRede.objects.create(rede=self.rede, produto=self.alface, unidade='UN', preco=D('3.66'), inicio=date(2026, 1, 1))
        PrecoRede.objects.create(rede=self.rede, produto=self.beterraba, unidade='KG', preco=D('4.33'), inicio=date(2026, 1, 1))
        for codigo in ('emef', 'emei', 'eja'):
            DocumentosSemana.objects.create(rede=self.rede, data=SEMANA, modalidade=self.m[codigo],
                                            empenhos='27028/2026', notas='32565541')
        SequenciaRecibo.objects.create(rede=self.rede, proximo=6505)
        self.modelo = ModeloRecibo.objects.get(codigo='MUNICIPAL_GRAVATAI', versao=1)
        self.nf_de_teste()

    def nf_de_teste(self, numero=32565541, modalidades=('emef', 'emei', 'eja')):
        """
        Fixture SÓ do banco de teste: a NF da semana autorizada e o programa da NF-e das modalidades, para que o gate
        fiscal da emissão (NF conferida) deixe emitir. Não corresponde a nota real: a 32565541 está ausente do sistema.
        """
        from fiscal.models import Nota, Participante, ProgramaEntrega, RegraFiscal
        from fornecimentos.models import Comprador, Programa
        from django.utils import timezone
        if not self.rede.comprador_id:
            self.rede.comprador = Comprador.objects.create(nome='COMPRADOR FICTÍCIO DOS TESTES', programa=Programa.objects.first())
            self.rede.save()
        participante, _ = Participante.objects.get_or_create(
            documento='00000000000000', defaults=dict(nome='COMPRADOR FICTÍCIO DOS TESTES', logradouro='Rua Ficticia', bairro='Centro Ficticio',
                                                      codigo_municipio='4309209', municipio='Gravataí', cep='94000000'))
        participante.comprador = self.rede.comprador
        participante.save()
        # Agrupamento exclusivamente sintético: não representa programa ou
        # vínculo fiscal dos documentos históricos com estes números.
        programa, _ = ProgramaEntrega.objects.get_or_create(nome='TESTE SINTÉTICO COMPARTILHADO')
        for codigo in modalidades:
            Modalidade.objects.filter(pk=self.m[codigo].pk).update(programa_entrega=programa)
            self.m[codigo].refresh_from_db()
        self.rede.comprador.documento = participante.documento
        self.rede.comprador.save()
        nota = Nota.objects.create(tipo=1, regra=RegraFiscal.objects.filter(tipo=1).first(), participante=participante,
                                   ambiente=1, numero=numero, serie=1, status=Nota.AUTORIZADA, empenho_numero='27028/2026',
                                   programa_entrega=programa, emissao=timezone.now(), valor_total=D('100'))
        from .fixtures_documentais import anexar_documento_ficticio
        return anexar_documento_ficticio(self, nota)

    def sem_nf_de_teste(self):
        from fiscal.models import Nota, CapturaConsulta, ProgramacaoConsulta
        CapturaConsulta.objects.filter(nota__numero=32565541).delete()
        ProgramacaoConsulta.objects.filter(nota__numero=32565541).delete()
        Nota.objects.filter(numero=32565541).delete()
        Modalidade.objects.filter(rede=self.rede).update(programa_entrega=None)
        for m in self.m.values():
            m.refresh_from_db()

    def _equipe(self, nome, perfil):
        user = User.objects.create_user(nome, password='x', is_staff=True)
        MembroEquipe.objects.create(user=user, perfil=perfil)
        return user

    def publicar(self):
        servicos.publicar_modelo(self.modelo, self.admin)
        self.modelo.refresh_from_db()

    def entrega(self, escola, modalidade, itens, data=SEMANA, rota=None):
        vinculo = escola.vinculos.filter(modalidade=modalidade).first()
        e = Entrega.objects.create(rede=self.rede, data=data, escola=escola, modalidade=modalidade,
                                   rota=rota or (vinculo.rota if vinculo and vinculo.rota_id else escola.rota_padrao))
        for ordem, (produto, qtd) in enumerate(itens.items()):
            ItemEntrega.objects.create(entrega=e, produto=produto, ordem=ordem, quantidade_original=D(qtd), quantidade=D(qtd))
        return e


# ─── Modelos por rede ────────────────────────────────────────────────────────

class ModeloTests(Base):
    def test_municipal_nasce_em_rascunho_e_estadual_aguardando(self):
        self.assertEqual(self.modelo.status, ModeloRecibo.RASCUNHO)
        estadual = ModeloRecibo.objects.get(codigo='ESTADUAL_RS')
        self.assertEqual((estadual.status, estadual.renderizador), (ModeloRecibo.AGUARDANDO, ''))

    def test_rascunho_nao_emite_mas_tem_previa(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        with self.assertRaises(servicos.SemModelo):
            servicos.emitir(self.rede, SEMANA, self.adm)
        pdf = servicos.pdf_previa(self.rede, SEMANA, modelo=self.modelo)
        textos, paginas = conteudo_pdf(pdf)
        self.assertIn('(PR\\311VIA \\227 N\\303O V\\301LIDO)', ''.join(textos), 'marca d\'água de prévia')
        self.assertIn('(PR\\311VIA)', ''.join(textos), 'no lugar do número')
        self.assertFalse(Recibo.objects.exists())

    def test_rede_estadual_nunca_usa_o_modelo_municipal(self):
        self.publicar()
        with self.assertRaisesMessage(servicos.SemModelo, 'aguardando o modelo oficial'):
            servicos.modelo_para(self.estadual, SEMANA)
        with self.assertRaisesMessage(servicos.SemModelo, 'outra rede'):
            escola = Escola.objects.create(rede=self.estadual, nome='E.E. Teste')
            mod = Modalidade.objects.create(rede=self.estadual, codigo='pnae', nome='PNAE', coluna_recibo='EMEF')
            Entrega.objects.create(rede=self.estadual, data=SEMANA, escola=escola, modalidade=mod)
            ItemEntrega.objects.create(entrega=Entrega.objects.get(escola=escola), produto=self.alface,
                                       quantidade_original=1, quantidade=1)
            servicos.pdf_previa(self.estadual, SEMANA, modelo=self.modelo)
        SequenciaRecibo.objects.create(rede=self.estadual, proximo=1)
        with self.assertRaises(servicos.SemModelo):
            servicos.emitir(self.estadual, SEMANA, self.adm)

    def test_modelo_sem_layout_nao_publica_e_publicar_inativa_o_anterior(self):
        with self.assertRaisesMessage(ValidationError, 'sem layout'):
            servicos.publicar_modelo(ModeloRecibo.objects.get(codigo='ESTADUAL_RS'), self.admin)
        self.publicar()
        v2 = ModeloRecibo.objects.create(codigo='MUNICIPAL_GRAVATAI', versao=2, nome='v2', rede=self.rede,
                                         renderizador='municipal_gravatai_v1', configuracao=self.modelo.configuracao)
        servicos.publicar_modelo(v2, self.admin)
        self.modelo.refresh_from_db()
        self.assertEqual((self.modelo.status, servicos.modelo_para(self.rede, SEMANA)), (ModeloRecibo.INATIVO, v2))

    def test_dois_publicados_ao_mesmo_tempo_e_erro(self):
        self.publicar()
        ModeloRecibo.objects.create(codigo='OUTRO', versao=1, nome='outro', rede=self.rede, status=ModeloRecibo.PUBLICADO,
                                    renderizador='municipal_gravatai_v1')
        with self.assertRaisesMessage(servicos.SemModelo, 'mais de um modelo'):
            servicos.modelo_para(self.rede, SEMANA)


# ─── Emissão ─────────────────────────────────────────────────────────────────

class EmissaoTests(Base):
    def setUp(self):
        super().setUp()
        self.publicar()

    def test_tres_vias_na_mesma_folha_a4(self):
        self.entrega(self.alfa, self.m['emef'], {self.beterraba: '18', self.alface: '0'})
        [recibo], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        pdf = servicos.pdf_emitidos([recibo])
        textos, paginas = conteudo_pdf(pdf)
        self.assertEqual(paginas, 1, 'uma folha por recibo')
        self.assertIn(b'/MediaBox [ 0 0 595.2756 841.8898 ]', pdf, 'A4 retrato')
        pagina = ''.join(textos)
        for via in ('VIA ESCOLA', 'VIA SMED', 'VIA EMPRESA'):
            self.assertEqual(pagina.count(f'({via})'), 1, via)
        self.assertEqual(pagina.count('(6505)'), 3, 'o mesmo número nas três vias')
        self.assertEqual(pagina.count('(77,94)'), 3)

    def test_geometria_das_vias_bate_com_o_original(self):
        self.assertEqual(render.altura_via(7), 266.2)
        self.assertTrue(render.cabe_numa_folha(7, self.modelo.configuracao))
        self.assertFalse(render.cabe_numa_folha(9, self.modelo.configuracao))

    def test_snapshot_valores_e_coluna_da_modalidade(self):
        self.entrega(self.alfa, self.m['emef'], {self.beterraba: '18', self.alface: '2.5'})
        [r], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        itens = {i['produto']: i for i in r.dados['itens']}
        self.assertEqual((itens['BETERRABA']['total'], itens['ALFACE']['total']), ('77.94', '9.15'))
        self.assertEqual((r.dados['coluna'], r.dados['rota'], r.dados['empenhos'], r.dados['notas']),
                         ('EMEF', 1, '27028/2026', '32565541'))
        self.assertEqual(r.dados['total'], '87.09')

    def test_mesmo_predio_em_duas_modalidades_gera_dois_recibos(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.entrega(self.alfa, self.m['eja'], {self.alface: '3'})
        emitidos, _ = servicos.emitir(self.rede, SEMANA, self.adm)
        por_mod = {r.modalidade.codigo: r for r in emitidos}
        self.assertEqual((por_mod['emef'].dados['coluna'], por_mod['eja'].dados['coluna']), ('EMEF', 'EJA'))
        self.assertEqual(por_mod['eja'].dados['rota'], 2, 'rota-padrão do vínculo EJA, não a da escola')
        self.assertNotEqual(por_mod['emef'].numero, por_mod['eja'].numero)

    def test_numeracao_pelo_roteiro_deixa_vago_quem_nao_recebe(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})     # posição 0
        self.entrega(self.gama, self.m['emef'], {self.alface: '5'})     # posição 2 (Beta, posição 1, não recebe)
        emitidos, _ = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual(sorted(r.numero for r in emitidos), [6505, 6507])
        bloco = NumeracaoSemana.objects.get()
        self.assertEqual((bloco.inicio, bloco.quantidade), (6505, 4))
        self.assertEqual(SequenciaRecibo.objects.get().proximo, 6509, 'a semana seguinte começa depois do bloco')

    def test_numeracao_sequencial(self):
        SequenciaRecibo.objects.update(modo=SequenciaRecibo.SEQUENCIAL)
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.entrega(self.gama, self.m['emef'], {self.alface: '5'})
        emitidos, _ = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual([r.numero for r in emitidos], [6505, 6506])

    def test_emitir_de_novo_nao_duplica(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        servicos.emitir(self.rede, SEMANA, self.adm)
        emitidos, pulados = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual((emitidos, Recibo.objects.count()), ([], 1))
        self.assertIn('já emitido', pulados[0][1])

    def test_ausencia_de_entrega_nao_gera_recibo(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '0'})
        cancelada = self.entrega(self.gama, self.m['emef'], {self.alface: '4'})
        servicos.cancelar_entrega(cancelada, 'Cancelado pela SMED, e-mail de 24/10', self.adm)
        self.assertEqual(servicos.recibos_esperados(self.rede, SEMANA)['itens'], [])
        self.assertEqual(servicos.emitir(self.rede, SEMANA, self.adm), ([], []))

    def test_sem_nf_ou_empenho_fica_pendente(self):
        DocumentosSemana.objects.filter(modalidade=self.m['emef']).update(notas='')
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        emitidos, pulados = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual(emitidos, [])
        self.assertIn('falta o nº da NF', pulados[0][1])
        pdf = servicos.pdf_previa(self.rede, SEMANA)    # a prévia mostra o que há, com a marca de prévia
        self.assertTrue(pdf.startswith(b'%PDF'))

    def test_sem_preco_fica_pendente_sem_inventar(self):
        couve = Produto.objects.create(nome='COUVE', unidade='un')
        self.entrega(self.alfa, self.m['emef'], {couve: '3'})
        emitidos, pulados = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual(emitidos, [])
        self.assertIn('sem preço contratado', pulados[0][1])

    def test_modalidade_sem_coluna_fica_pendente(self):
        Modalidade.objects.filter(pk=self.m['emef'].pk).update(coluna_recibo='')
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.assertIn('não tem coluna', servicos.emitir(self.rede, SEMANA, self.adm)[1][0][1])

    def test_preco_alterado_depois_nao_muda_o_recibo(self):
        self.entrega(self.alfa, self.m['emef'], {self.beterraba: '18'})
        [r], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        antes = servicos.pdf_emitidos([r])
        PrecoRede.objects.filter(produto=self.beterraba).update(preco=D('9.99'))
        r.refresh_from_db()
        self.assertEqual(r.dados['itens'][0]['preco'], '4.33')
        self.assertEqual(servicos.pdf_emitidos([r]), antes, 'reimpressão idêntica')

    def test_hash_protege_a_copia_congelada(self):
        self.entrega(self.alfa, self.m['emef'], {self.beterraba: '18'})
        [r], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        Recibo.objects.filter(pk=r.pk).update(dados={**r.dados, 'total': '1.00'})
        r.refresh_from_db()
        with self.assertRaisesMessage(ValidationError, 'não conferem com o hash'):
            servicos.pdf_emitidos([r])

    def test_anular_e_reemitir_com_outro_numero(self):
        e = self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        [r], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        with self.assertRaisesMessage(ValidationError, '15 caracteres'):
            servicos.anular(r, self.direcao, 'erro')
        with self.assertRaisesMessage(ValidationError, 'Anule o recibo antes'):
            servicos.ajustar_item(e.itens.get(), '3', 'redução informada pela SMED', self.adm)
        servicos.anular(r, self.direcao, 'Quantidade corrigida pela SMED no e-mail de 27/10')
        with self.assertRaisesMessage(ValidationError, 'já está anulado'):
            servicos.anular(r, self.direcao, 'Quantidade corrigida pela SMED no e-mail de 27/10')
        servicos.ajustar_item(e.itens.get(), '3', 'redução informada pela SMED', self.adm)
        [novo], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertNotEqual(novo.numero, r.numero)
        self.assertEqual(novo.numero, 6509, 'o número da posição já foi usado: vai para depois do bloco')
        self.assertEqual(Recibo.objects.get(pk=r.pk).status, Recibo.ANULADO)

    def test_troca_temporaria_de_rota(self):
        e = self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        servicos.trocar_rota(e, self.r2, 'caminhão da rota 1 em manutenção', self.adm)
        [r], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        self.alfa.refresh_from_db()
        self.assertEqual((r.dados['rota'], self.alfa.rota_padrao), (2, self.r1))

    def test_quantidades_fracionadas_e_formato(self):
        self.assertEqual((render.quantidade('18'), render.quantidade('0.5'), render.quantidade('2.25')), ('18,0', '0,5', '2,25'))
        self.assertEqual(render.reais(D('1234.5')), '1.234,50')

    def test_consolidacoes_fecham_e_nao_misturam_unidades(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5', self.beterraba: '2'})
        self.entrega(self.beta, self.m['emei'], {self.alface: '1'})
        c = servicos.consolidacoes(servicos.recibos_esperados(self.rede, SEMANA)['itens'])
        self.assertEqual(c['geral'], D('5') * D('3.66') + D('2') * D('4.33') + D('3.66'))
        self.assertEqual(sum(c['por_modalidade'].values()), c['geral'])
        self.assertEqual(sum(c['por_rota'].values()), c['geral'])
        self.assertEqual(c['fisico'], {('ALFACE', 'UN'): D('6'), ('BETERRABA', 'KG'): D('2')})

    def test_variante_de_tabela_longa(self):
        produtos = {Produto.objects.create(nome=f'PRODUTO {i}', unidade='kg'): '1' for i in range(9)}
        for p in produtos:
            PrecoRede.objects.create(rede=self.rede, produto=p, unidade='KG', preco=D('1'), inicio=date(2026, 1, 1))
        self.entrega(self.alfa, self.m['emef'], produtos)
        emitidos, pulados = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual(emitidos, [])
        self.assertIn('variante longa', pulados[0][1])
        [r], _ = servicos.emitir(self.rede, SEMANA, self.adm, aceitar_variante_longa=True)
        textos, paginas = conteudo_pdf(servicos.pdf_emitidos([r]))
        self.assertEqual(paginas, 2, 'nove linhas: duas vias numa folha e a terceira inteira na seguinte')


# ─── Importação ──────────────────────────────────────────────────────────────

class ImportacaoTests(Base):
    def semana(self, quantidades, nome='semana.xlsx', escolas=None):
        escolas = escolas or [('EMEF', ['EMEF Alfa', 'E.M.E.F. Gama']), ('EMEI', ['EMEI Beta'])]
        conteudo = planilha_semana(escolas, ['ALFACE', 'BETERRABA'], quantidades,
                                   documentos=[('EMEF', '27028/2026', 32565541), ('EMEIS', '27028/2026; 28323/2026;', '1; 2')])
        return imp.receber_arquivo(self.rede, Importacao.SEMANA, nome, conteudo, self.adm)

    def test_nome_abreviado_vira_pendencia_com_sugestao_e_so_casa_confirmado(self):
        i, _ = self.semana({('EMEF Alfa', 'ALFACE'): 5, ('E.M.E.F. Gama', 'ALFACE'): 3})
        plano = imp.planejar_semana(self.rede, imp.ler_semana(i.arquivo.open('rb').read()))
        self.assertTrue(any('E.M.E.F. Gama' in p for p in plano['pendencias']))
        [n] = plano['nao_identificadas']
        self.assertEqual(n['sugestoes'][0], self.gama, 'a sugestão aponta a escola certa')
        with self.assertRaisesMessage(ValidationError, 'Resolva antes de aplicar'):
            imp.aplicar_semana(i, self.adm)
        self.assertFalse(NomeAlternativo.objects.exists(), 'nada é casado sozinho')
        imp.confirmar_nome(self.rede, 'E.M.E.F. Gama', self.gama, self.adm)
        self.assertEqual(NomeAlternativo.objects.get().confirmado_por, self.adm)

    def test_importa_semana_e_documentos(self):
        Modalidade.objects.filter(pk=self.m['emei'].pk).update(rotulos_planilha=['EMEIS'])
        imp.confirmar_nome(self.rede, 'E.M.E.F. Gama', self.gama, self.adm)
        i, nova = self.semana({('EMEF Alfa', 'ALFACE'): 5, ('E.M.E.F. Gama', 'BETERRABA'): 1.5, ('EMEI Beta', 'ALFACE'): 2})
        self.assertTrue(nova)
        imp.aplicar_semana(i, self.adm)
        self.assertEqual(Entrega.objects.filter(data=SEMANA).count(), 3)
        gama = Entrega.objects.get(escola=self.gama)
        self.assertEqual((gama.itens.get().quantidade, gama.rota), (D('1.5'), self.r2))
        self.assertEqual(DocumentosSemana.objects.get(data=SEMANA, modalidade=self.m['emei']).empenhos,
                         '27028/2026; 28323/2026', 'o ponto e vírgula final da planilha sai')

    def test_mesmo_arquivo_nao_importa_duas_vezes(self):
        imp.confirmar_nome(self.rede, 'E.M.E.F. Gama', self.gama, self.adm)
        Modalidade.objects.filter(pk=self.m['emei'].pk).update(rotulos_planilha=['EMEIS'])
        conteudo = planilha_semana([('EMEF', ['EMEF Alfa'])], ['ALFACE'], {('EMEF Alfa', 'ALFACE'): 5})
        i, _ = imp.receber_arquivo(self.rede, Importacao.SEMANA, 'semana.xlsx', conteudo, self.adm)
        imp.aplicar_semana(i, self.adm)
        de_novo, nova = imp.receber_arquivo(self.rede, Importacao.SEMANA, 'outro nome.xlsx', conteudo, self.adm)
        self.assertEqual((de_novo, nova), (i, False))
        self.assertEqual(Importacao.objects.count(), 1)
        with self.assertRaisesMessage(ValidationError, 'já está aplicada'):
            imp.aplicar_semana(de_novo, self.adm)

    def test_planilha_substitutiva_exige_motivo_e_nao_mexe_em_recibo_emitido(self):
        imp.confirmar_nome(self.rede, 'E.M.E.F. Gama', self.gama, self.adm)
        Modalidade.objects.filter(pk=self.m['emei'].pk).update(rotulos_planilha=['EMEIS'])
        primeira, _ = self.semana({('EMEF Alfa', 'ALFACE'): 5, ('E.M.E.F. Gama', 'ALFACE'): 3})
        imp.aplicar_semana(primeira, self.adm)
        corrigida, _ = self.semana({('EMEF Alfa', 'ALFACE'): 4, ('E.M.E.F. Gama', 'ALFACE'): 3}, nome='corrigida.xlsx')
        plano = imp.planejar_semana(self.rede, imp.ler_semana(corrigida.arquivo.open('rb').read()))
        self.assertEqual(len(plano['mudancas']), 1, 'a prévia mostra só o que muda')
        with self.assertRaisesMessage(ValidationError, 'informe o motivo'):
            imp.aplicar_semana(corrigida, self.adm)
        imp.aplicar_semana(corrigida, self.adm, 'Correção da SMED, e-mail de 30/09')
        self.assertEqual(Entrega.objects.get(escola=self.alfa).itens.get().quantidade, D('4'))
        # recibo emitido: nova versão que muda a entrega é barrada
        self.publicar()
        servicos.emitir(self.rede, SEMANA, self.adm)
        terceira, _ = self.semana({('EMEF Alfa', 'ALFACE'): 9, ('E.M.E.F. Gama', 'ALFACE'): 3}, nome='terceira.xlsx')
        with self.assertRaisesMessage(ValidationError, 'conflita'):
            imp.aplicar_semana(terceira, self.adm, 'Mais uma correção da SMED')
        self.assertEqual(Entrega.objects.get(escola=self.alfa).itens.get().quantidade, D('4'))

    def test_cancelamento_da_semana_por_documento_word(self):
        imp.confirmar_nome(self.rede, 'E.M.E.F. Gama', self.gama, self.adm)
        i, _ = self.semana({('EMEF Alfa', 'ALFACE'): 5, ('E.M.E.F. Gama', 'ALFACE'): 3})
        imp.aplicar_semana(i, self.adm)
        gama = Entrega.objects.get(escola=self.gama)
        with self.assertRaisesMessage(ValidationError, 'motivo'):
            servicos.cancelar_entrega(gama, '', self.adm)
        servicos.cancelar_entrega(gama, 'Cancelamento da semana 26/10 (Word da SMED)', self.adm)
        self.publicar()
        emitidos, _ = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual([r.escola for r in emitidos], [self.alfa])
        self.assertEqual(gama.history.first().history_change_reason[:9], 'cancelada')

    def test_grupo_sem_rotulo_cadastrado_e_pendencia(self):
        i, _ = self.semana({('EMEF Alfa', 'ALFACE'): 5}, escolas=[('ABEMGRA', ['EMEF Alfa'])])
        plano = imp.planejar_semana(self.rede, imp.ler_semana(i.arquivo.open('rb').read()))
        self.assertTrue(any('Grupo "ABEMGRA"' in p for p in plano['pendencias']), 'nada é adivinhado')

    def test_cadastro_pede_decisao_para_nome_parecido_e_cria_vinculo_com_a_rota_da_linha(self):
        conteudo = planilha_cadastros([('EMEF', 'EMEF Delta', 'Rua D', 3), ('EJA', 'EMEF Delta - EJA', 'Rua D', 4)])
        i, _ = imp.receber_arquivo(self.rede, Importacao.CADASTROS, 'cad.xlsx', conteudo, self.adm)
        with self.assertRaisesMessage(ValidationError, 'Decida'):
            imp.aplicar_cadastros(i, self.adm)
        imp.aplicar_cadastros(i, self.adm, {'EMEF Delta': 'nova', 'EMEF Delta - EJA': 'igual:EMEF Delta'})
        delta = Escola.objects.get(nome='EMEF Delta')
        self.assertFalse(Escola.objects.filter(nome='EMEF Delta - EJA').exists(), 'mesma escola, não duas')
        self.assertEqual(imp.achar_escola(self.rede, 'EMEF Delta - EJA'), delta)
        eja = delta.vinculos.get(modalidade=self.m['eja'])
        self.assertEqual((delta.rota_padrao.numero, eja.rota.numero), (3, 4))


# ─── Telas e permissões ──────────────────────────────────────────────────────

class TelasTests(Base):
    def test_acesso_por_perfil(self):
        for usuario, esperado in ((self.adm, 200), (self.direcao, 200), (self.tesoureiro, 200), (self.operador, 403)):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(reverse('recibos')).status_code, esperado, usuario.username)
        self.client.force_login(self.tesoureiro)
        self.assertEqual(self.client.post(reverse('recibos_emitir'), {'data': SEMANA.isoformat()}).status_code, 403)
        self.assertEqual(self.client.get(reverse('recibos_importar')).status_code, 403)

    def test_painel_mostra_modelo_pendencias_e_conferencia(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.client.force_login(self.adm)
        pagina = self.client.get(reverse('recibos') + f'?data={SEMANA.isoformat()}')
        self.assertContains(pagina, 'nenhum modelo de recibo publicado')
        self.publicar()
        pagina = self.client.get(reverse('recibos') + f'?data={SEMANA.isoformat()}')
        self.assertContains(pagina, 'EMEF Alfa')
        self.assertContains(pagina, 'Total geral')

    def test_emitir_imprimir_e_anular_pela_tela(self):
        self.publicar()
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.client.force_login(self.adm)
        self.client.post(reverse('recibos_emitir'), {'rede': self.rede.codigo, 'data': SEMANA.isoformat()})
        r = Recibo.objects.get()
        pdf = self.client.get(reverse('recibos_imprimir') + f'?data={SEMANA.isoformat()}&recibo={r.pk}')
        self.assertEqual(pdf['Content-Type'], 'application/pdf')
        self.assertEqual(self.client.post(reverse('recibos_anular', args=[r.pk]), {'motivo': 'x' * 20}).status_code, 403,
                         'o administrativo emite, mas não anula')
        self.client.force_login(self.direcao)
        self.client.post(reverse('recibos_anular', args=[r.pk]), {'motivo': 'Lançado com a quantidade errada'})
        self.assertEqual(Recibo.objects.get().status, Recibo.ANULADO)

    def test_importar_pela_tela_e_confirmar_nomes(self):
        self.client.force_login(self.adm)
        conteudo = planilha_semana([('EMEF', ['EMEF Alfa', 'E.M.E.F. Gama'])], ['ALFACE'], {('EMEF Alfa', 'ALFACE'): 2})
        from django.core.files.uploadedfile import SimpleUploadedFile
        resposta = self.client.post(reverse('recibos_importar'), {
            'rede': self.rede.codigo, 'tipo': 'semana',
            'arquivo': SimpleUploadedFile('semana.xlsx', conteudo)}, follow=True)
        self.assertContains(resposta, 'Escolas não identificadas')
        i = Importacao.objects.get()
        self.client.post(reverse('recibos_importacao', args=[i.pk]), {'acao': 'nomes', 'nome_0': self.gama.pk})
        self.assertEqual(imp.achar_escola(self.rede, 'E.M.E.F. Gama'), self.gama)

    def test_tela_da_entrega_ajusta_troca_rota_e_cancela(self):
        e = self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.client.force_login(self.tesoureiro)
        self.assertEqual(self.client.get(reverse('recibos_entrega', args=[e.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse('recibos_entrega', args=[e.pk]), {'acao': 'cancelar', 'motivo': 'x' * 12}
                                          ).status_code, 404, 'o tesoureiro vê, mas não prepara')
        self.client.force_login(self.adm)
        item = e.itens.get()
        self.client.post(reverse('recibos_entrega', args=[e.pk]),
                         {'acao': 'ajustar', 'item': item.pk, 'quantidade': '3,5', 'motivo': 'redução da SMED 24/10'})
        self.client.post(reverse('recibos_entrega', args=[e.pk]),
                         {'acao': 'rota', 'rota': self.r2.pk, 'motivo': 'rota 1 sem caminhão'})
        item.refresh_from_db()
        e.refresh_from_db()
        self.assertEqual((item.quantidade, item.quantidade_original, e.rota), (D('3.5'), D('5'), self.r2))
        pagina = self.client.get(reverse('recibos_entrega', args=[e.pk]))
        self.assertContains(pagina, 'redução da SMED 24/10')
        self.client.post(reverse('recibos_entrega', args=[e.pk]), {'acao': 'cancelar', 'motivo': 'cancelada pela SMED'})
        e.refresh_from_db()
        self.assertEqual(e.status, Entrega.CANCELADA)

    def test_modelos_e_publicacao_so_pelo_administrador(self):
        self.client.force_login(self.direcao)
        self.assertContains(self.client.get(reverse('recibos_modelos')), 'Aguardando o modelo oficial')
        self.assertEqual(self.client.post(reverse('recibos_modelos'), {'modelo': self.modelo.pk}).status_code, 404)
        self.client.force_login(self.admin)
        self.client.post(reverse('recibos_modelos'), {'modelo': self.modelo.pk})
        self.modelo.refresh_from_db()
        self.assertEqual(self.modelo.status, ModeloRecibo.PUBLICADO)

    def test_admin_nao_altera_recibo_nem_entrega(self):
        pedido = RequestFactory().get('/')
        pedido.user = self.admin
        for modelo in (Recibo, Entrega, ItemEntrega, Importacao, NumeracaoSemana):
            a = admin.site._registry[modelo]
            self.assertFalse(a.has_change_permission(pedido) or a.has_add_permission(pedido) or a.has_delete_permission(pedido))


# ─── Ensaio com a planilha real (opcional) ───────────────────────────────────

class PlanilhaRealTests(Base):
    """Roda só com RECIBOS_PLANILHA_REFERENCIA=/caminho/Recibos - 26-10.xlsx (o arquivo não fica no repositório)."""

    def test_leitura_da_planilha_real(self):
        caminho = os.environ.get('RECIBOS_PLANILHA_REFERENCIA')
        if not caminho or not os.path.exists(caminho):
            self.skipTest('planilha de referência não informada')
        conteudo = open(caminho, 'rb').read()
        lido = imp.ler_semana(conteudo)
        self.assertEqual(lido['semana'], date(2026, 10, 26))
        self.assertEqual(len(lido['escolas']), 104)
        self.assertEqual({g for g in lido['grupos'].values()}, {'ABEMGRA', 'FILANTÓPICAS II', 'EMEF', 'EMEI', 'QUILOMBOLAS', 'EJA'})
        cad = imp.ler_cadastros(conteudo)
        self.assertEqual(len(cad['linhas']), 104)
