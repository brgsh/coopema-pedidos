"""Fechamento operacional: empenhos e NFs com fonte e conferência, consolidado histórico na simulação, rotas por
modalidade, prévia inequívoca e nenhum recibo pendente pelos caminhos de emissão definitiva."""

from datetime import date, datetime
from decimal import Decimal as D

from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from fiscal.models import Nota, Participante, RegraFiscal
from pedidos.models import Produto

from . import importacao as imp
from . import servicos
from . import smed_servicos as ss
from .models import DocumentosSemana, Importacao, Recibo
from .test_smed import OUTUBRO, planilha_smed
from .tests import MIDIA, SEMANA, Base, planilha_semana


@override_settings(MEDIA_ROOT=MIDIA)
class DocumentosTests(Base):
    def setUp(self):
        super().setUp()
        self.sem_nf_de_teste()     # aqui a conferência parte do zero

    def nota(self, numero, empenho='27028/2026'):
        participante = Participante.objects.get(documento='00000000000000')
        nota = Nota.objects.create(tipo=1, regra=RegraFiscal.objects.filter(tipo=1).first(), participante=participante,
                                   ambiente=1, numero=numero, serie=1, status=Nota.AUTORIZADA, empenho_numero=empenho,
                                   emissao=timezone.now(), valor_total=D('100'))
        from .fixtures_documentais import anexar_documento_ficticio
        return anexar_documento_ficticio(self, nota)

    def test_registro_exige_fonte_e_formato(self):
        with self.assertRaisesMessage(ValidationError, 'fonte'):
            ss.registrar_documentos(self.rede, SEMANA, self.m['emef'], '27028/2026', '32565541', '', self.adm)
        with self.assertRaisesMessage(ValidationError, 'número/ano'):
            ss.registrar_documentos(self.rede, SEMANA, self.m['emef'], '27028', '32565541', 'e-mail', self.adm)
        with self.assertRaisesMessage(ValidationError, 'só números'):
            ss.registrar_documentos(self.rede, SEMANA, self.m['emef'], '27028/2026', 'NF 1', 'e-mail', self.adm)
        doc = ss.registrar_documentos(self.rede, SEMANA, self.m['emef'], '27028/2026, 28323/2026;', '1 2', 'e-mail 26/10', self.adm)
        self.assertEqual((doc.empenhos, doc.notas, doc.registrado_por), ('27028/2026; 28323/2026', '1; 2', self.adm))

    def test_nf_fora_do_sistema_fica_pendente_e_a_do_sistema_e_conferida(self):
        nota = self.nota(32565541)
        doc = ss.registrar_documentos(self.rede, SEMANA, self.m['emef'], '27028/2026', '32565541; 32565999', 'NF-e emitidas', self.adm)
        r = {c['numero']: c for c in ss.conferir_documentos(doc)}
        self.assertFalse(r['32565999']['conferida'])
        self.assertIn('não localizada', r['32565999']['problemas'][0])
        self.assertIn('modalidade sem programa da NF-e', ' '.join(r['32565541']['problemas']), 'programa não é igualado por nome')
        from fiscal.models import ProgramaEntrega
        programa = ProgramaEntrega.objects.create(nome='EMEF SINTÉTICO')
        ss.definir_programa_nfe(self.m['emef'], programa, self.direcao, 'decisão fictícia do teste')
        doc.refresh_from_db()
        self.assertFalse({c['numero']: c for c in ss.conferir_documentos(doc)}['32565541']['conferida'],
                         'programa da modalidade não preenche o da NF automaticamente')
        nota.programa_entrega = programa
        nota.save()
        self.assertFalse({c['numero']:c for c in ss.conferir_documentos(doc)}['32565541']['conferida'],
                         'alteração de metadados exige consulta novamente')
        from .fixtures_documentais import simular_captura
        simular_captura(nota)
        self.assertTrue({c['numero']: c for c in ss.conferir_documentos(doc)}['32565541']['conferida'])

    def test_empenho_divergente(self):
        self.nota(32565541, empenho='11111/2026')
        doc = ss.registrar_documentos(self.rede, SEMANA, self.m['emef'], '27028/2026', '32565541', 'NF-e emitidas', self.adm)
        self.assertIn('empenho da nota (11111/2026)', ' '.join(ss.conferir_documentos(doc)[0]['problemas']))

    def test_tela_e_permissao(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.client.force_login(self.tesoureiro)
        self.assertEqual(self.client.get(reverse('recibos_documentos') + f'?data={SEMANA}').status_code, 200)
        self.assertEqual(self.client.post(reverse('recibos_documentos') + f'?data={SEMANA}',
                                          {'modalidade': self.m['emef'].pk, 'empenhos': '1/2026', 'notas': '1', 'fonte': 'x' * 6}).status_code, 404)
        self.client.force_login(self.adm)
        self.client.post(reverse('recibos_documentos') + f'?data={SEMANA}',
                         {'modalidade': self.m['emef'].pk, 'empenhos': '9/2026', 'notas': '7', 'fonte': 'e-mail SMED'})
        self.assertEqual(DocumentosSemana.objects.get(data=SEMANA, modalidade=self.m['emef']).fonte, 'e-mail SMED')


@override_settings(MEDIA_ROOT=MIDIA)
class ReferenciaConsolidadaTests(Base):
    def test_simulacao_mostra_o_consolidado(self):
        from .models import Modalidade
        Modalidade.objects.filter(pk=self.m['emef'].pk).update(rotulos_planilha=['EMEFS'])
        conteudo = planilha_smed(grupo='EMEFS', produto='ALFACE', unidade='UNIDADE', colunas=('1 X',),
                                 escolas=[('EMEF Alfa', [35 + 5 / 9]), ('EMEF Gama', [8 + 8 / 9])],
                                 cronograma=[(datetime(2026, 10, 26), 'ENTREGA DE 45 UNIDADES')])
        lote, _ = ss.receber_lote(self.rede, OUTUBRO, [('EMEFS ALFACE.xlsx', conteudo)], self.adm)
        consolidado = planilha_semana([('EMEF', ['EMEF Alfa', 'EMEF Gama'])], ['ALFACE'],
                                      {('EMEF Alfa', 'ALFACE'): 36, ('EMEF Gama', 'ALFACE'): 8})
        imp.receber_arquivo(self.rede, Importacao.SEMANA, 'Recibos - 26-10.xlsx', consolidado, self.adm)   # só recebido
        s = ss.simular_arredondamento(lote.arquivos.get(), SEMANA, '1')
        linhas = {l['escola']: l for l in s['linhas']}
        self.assertEqual((linhas['EMEF Alfa']['consolidado'], linhas['EMEF Alfa']['igual_consolidado']), (D('36'), True))
        self.assertEqual((linhas['EMEF Gama']['arredondado'], linhas['EMEF Gama']['consolidado'],
                          linhas['EMEF Gama']['igual_consolidado']), (D('9'), D('8'), False))
        self.assertEqual((s['total_consolidado'], s['consolidado']), (D('44'), 'Recibos - 26-10.xlsx'))


@override_settings(MEDIA_ROOT=MIDIA)
class FechamentoTests(Base):
    def test_rotas_por_modalidade_a_conferir(self):
        [v] = ss.rotas_a_conferir(self.rede)
        self.assertEqual((v.escola, v.modalidade, v.rota, v.escola.rota_padrao), (self.alfa, self.m['eja'], self.r2, self.r1))

    def test_pendente_nao_sai_pelos_caminhos_definitivos(self):
        tempero = Produto.objects.create(nome='TEMPERO VERDE', unidade='maço')
        self.entrega(self.alfa, self.m['eja'], {tempero: '6'})
        self.publicar()
        self.client.force_login(self.adm)
        self.client.post(reverse('recibos_emitir'), {'rede': self.rede.codigo, 'data': SEMANA.isoformat()})
        self.assertFalse(Recibo.objects.exists())
        resposta = self.client.get(reverse('recibos_imprimir') + f'?data={SEMANA.isoformat()}')
        self.assertNotEqual(resposta.get('Content-Type'), 'application/pdf', 'impressão definitiva só de emitidos')
        previa = self.client.get(reverse('recibos_previa') + f'?data={SEMANA.isoformat()}')
        self.assertEqual(previa['Content-Type'], 'application/pdf', 'a prévia (marcada) continua disponível')
